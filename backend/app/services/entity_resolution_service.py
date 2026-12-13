"""Store-scoped customer, alias, and household entity resolution service."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.household import CustomerAlias, HouseholdAccount, HouseholdMember
from app.models.ledger import Customer
from app.repositories.customer_repo import normalize_phone_digits


@dataclass(frozen=True)
class ResolvedEntity:
    customer_id: int
    customer_name: str
    customer_code: str
    phone: str
    status: str
    matched_by: str
    matched_text: str
    confidence: float
    household_id: int | None = None
    household_name: str | None = None
    household_role: str | None = None
    primary_customer_id: int | None = None
    primary_customer_name: str | None = None
    can_make_purchases: bool = True
    can_make_payments: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "customer_id": self.customer_id,
            "customer_name": self.customer_name,
            "customer_code": self.customer_code,
            "phone": self.phone,
            "status": self.status,
            "matched_by": self.matched_by,
            "matched_text": self.matched_text,
            "confidence": self.confidence,
            "household_id": self.household_id,
            "household_name": self.household_name,
            "household_role": self.household_role,
            "primary_customer_id": self.primary_customer_id,
            "primary_customer_name": self.primary_customer_name,
            "can_make_purchases": self.can_make_purchases,
            "can_make_payments": self.can_make_payments,
        }


@dataclass(frozen=True)
class EntityMention:
    position: int
    matched_text: str
    candidates: list[ResolvedEntity] = field(default_factory=list)


@dataclass(frozen=True)
class ResolutionOutcome:
    status: str  # "none" | "resolved" | "ambiguous" | "permission_denied"
    account_customer: ResolvedEntity | None = None
    actor_customer: ResolvedEntity | None = None
    household_id: int | None = None
    household_name: str | None = None
    candidates: list[ResolvedEntity] = field(default_factory=list)
    options: list[str] = field(default_factory=list)
    reason: str = ""


def _is_boundary_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return not (cat.startswith("L") or cat.startswith("M") or cat.startswith("N"))


def find_phrase_positions(text_lower: str, phrase_lower: str) -> list[int]:
    """Find Indic-safe boundary-aligned occurrences of phrase_lower inside text_lower."""
    if not phrase_lower:
        return []
    positions: list[int] = []
    start = 0
    plen = len(phrase_lower)
    tlen = len(text_lower)
    while True:
        idx = text_lower.find(phrase_lower, start)
        if idx == -1:
            break
        left_ok = idx == 0 or _is_boundary_char(text_lower[idx - 1])
        end_idx = idx + plen
        right_ok = end_idx == tlen or _is_boundary_char(text_lower[end_idx])
        if left_ok and right_ok:
            positions.append(idx)
        start = idx + 1
    return positions


def _load_store_directory(
    db: Session, store_id: int
) -> tuple[
    dict[int, Customer],
    list[tuple[CustomerAlias, Customer]],
    dict[int, HouseholdAccount],
    dict[int, list[HouseholdMember]],
]:
    customers = {
        c.id: c
        for c in db.execute(
            select(Customer).where(Customer.store_id == store_id).order_by(Customer.id)
        ).scalars()
    }
    aliases = [
        (a, customers[a.customer_id])
        for a in db.execute(
            select(CustomerAlias)
            .where(CustomerAlias.store_id == store_id)
            .order_by(CustomerAlias.id)
        ).scalars()
        if a.customer_id in customers
    ]
    households = {
        hh.id: hh
        for hh in db.execute(
            select(HouseholdAccount)
            .where(HouseholdAccount.store_id == store_id, HouseholdAccount.status == "active")
            .order_by(HouseholdAccount.id)
        ).scalars()
    }
    members_by_cust: dict[int, list[HouseholdMember]] = {}
    for m in db.execute(
        select(HouseholdMember)
        .where(HouseholdMember.store_id == store_id, HouseholdMember.status == "active")
        .order_by(HouseholdMember.id)
    ).scalars():
        if m.household_id in households:
            members_by_cust.setdefault(m.customer_id, []).append(m)
    return customers, aliases, households, members_by_cust


def _build_resolved_entity(
    cust: Customer,
    *,
    matched_by: str,
    matched_text: str,
    confidence: float,
    customers: dict[int, Customer],
    households: dict[int, HouseholdAccount],
    members_by_cust: dict[int, list[HouseholdMember]],
) -> ResolvedEntity:
    household_id: int | None = None
    household_name: str | None = None
    household_role: str | None = None
    primary_customer_id: int | None = None
    primary_customer_name: str | None = None
    can_purchase = True
    can_pay = True

    primary_hh = next(
        (hh for hh in households.values() if hh.primary_customer_id == cust.id),
        None,
    )
    if primary_hh is not None:
        household_id = primary_hh.id
        household_name = primary_hh.household_name
        household_role = "primary"
        primary_customer_id = cust.id
        primary_customer_name = cust.name
    else:
        m_list = members_by_cust.get(cust.id, [])
        if m_list:
            m = m_list[0]
            hh = households.get(m.household_id)
            if hh is not None:
                household_id = hh.id
                household_name = hh.household_name
                household_role = m.role
                primary_cust = customers.get(hh.primary_customer_id)
                primary_customer_id = hh.primary_customer_id
                primary_customer_name = primary_cust.name if primary_cust else None
                can_purchase = bool(m.can_make_purchases)
                can_pay = bool(m.can_make_payments)

    return ResolvedEntity(
        customer_id=cust.id,
        customer_name=cust.name,
        customer_code=cust.customer_code,
        phone=cust.phone,
        status=cust.status,
        matched_by=matched_by,
        matched_text=matched_text,
        confidence=confidence,
        household_id=household_id,
        household_name=household_name,
        household_role=household_role,
        primary_customer_id=primary_customer_id,
        primary_customer_name=primary_customer_name,
        can_make_purchases=can_purchase,
        can_make_payments=can_pay,
    )


def resolve_query(db: Session, store_id: int, query: str) -> list[ResolvedEntity]:
    """Resolve an arbitrary search query to candidate store customers without guessing."""
    cleaned = query.strip()
    if not cleaned:
        return []
    low = cleaned.lower()
    digits = normalize_phone_digits(cleaned)

    customers, aliases, households, members_by_cust = _load_store_directory(db, store_id)
    best_by_id: dict[int, ResolvedEntity] = {}

    def record(cust: Customer, matched_by: str, matched_text: str, conf: float) -> None:
        prev = best_by_id.get(cust.id)
        if prev is None or conf > prev.confidence:
            best_by_id[cust.id] = _build_resolved_entity(
                cust,
                matched_by=matched_by,
                matched_text=matched_text,
                confidence=conf,
                customers=customers,
                households=households,
                members_by_cust=members_by_cust,
            )

    for cust in customers.values():
        if cust.customer_code.lower() == low:
            record(cust, "code", cust.customer_code, 1.0)
        elif digits and digits in {
            normalize_phone_digits(cust.phone),
            normalize_phone_digits(cust.alternate_phone),
        } - {""}:
            record(cust, "phone", cust.phone or cust.alternate_phone, 1.0)
        elif cust.name.strip().lower() == low:
            record(cust, "name", cust.name, 0.98)

    for alias_row, cust in aliases:
        if alias_row.alias.strip().lower() == low:
            record(cust, "alias", alias_row.alias, 0.95)

    for hh in households.values():
        if hh.household_name.strip().lower() == low:
            primary = customers.get(hh.primary_customer_id)
            if primary is not None:
                record(primary, "household", hh.household_name, 0.92)

    return sorted(best_by_id.values(), key=lambda c: (-c.confidence, c.customer_id))


def scan_command_entities(
    db: Session, store_id: int, normalized_text: str
) -> list[EntityMention]:
    """Scan command text for active customer names, aliases, codes, and household names."""
    text_lower = normalized_text.lower()
    customers, aliases, households, members_by_cust = _load_store_directory(db, store_id)

    # Group matches by normalized matched phrase -> distinct customers.
    term_entries: dict[str, list[tuple[int, ResolvedEntity]]] = {}

    def add_term(term: str, cust: Customer, matched_by: str, conf: float) -> None:
        if cust.status != "active":
            return
        t_low = " ".join(term.strip().lower().split())
        if not t_low:
            return
        positions = find_phrase_positions(text_lower, t_low)
        if not positions:
            return
        pos = positions[0]
        ent = _build_resolved_entity(
            cust,
            matched_by=matched_by,
            matched_text=term.strip(),
            confidence=conf,
            customers=customers,
            households=households,
            members_by_cust=members_by_cust,
        )
        bucket = term_entries.setdefault(t_low, [])
        if not any(existing.customer_id == ent.customer_id for _, existing in bucket):
            bucket.append((pos, ent))
        else:
            # Keep higher-confidence descriptor for same customer
            for i, (old_pos, old_ent) in enumerate(bucket):
                if old_ent.customer_id == ent.customer_id and ent.confidence > old_ent.confidence:
                    bucket[i] = (min(old_pos, pos), ent)

    for cust in customers.values():
        add_term(cust.name, cust, "name", 1.0)
        if cust.customer_code:
            add_term(cust.customer_code, cust, "code", 1.0)
        norm_phone = normalize_phone_digits(cust.phone)
        if len(norm_phone) == 10:
            add_term(norm_phone, cust, "phone", 1.0)
        norm_alt = normalize_phone_digits(cust.alternate_phone)
        if len(norm_alt) == 10:
            add_term(norm_alt, cust, "phone", 1.0)

    for alias_row, cust in aliases:
        add_term(alias_row.alias, cust, "alias", 0.95)

    for hh in households.values():
        primary = customers.get(hh.primary_customer_id)
        if primary is not None:
            add_term(hh.household_name, primary, "household", 0.92)

    # Prefer longest phrase when one matched term is a strict substring overlapping another
    # (e.g., "Ramesh Kumar" subsumes "Ramesh" at the same position for the same customer).
    ordered_terms = sorted(term_entries.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    accepted: list[tuple[str, int, list[ResolvedEntity]]] = []
    for term_low, items in ordered_terms:
        pos = min(p for p, _ in items)
        end = pos + len(term_low)
        subsumed = False
        for acc_term, acc_pos, _acc_cands in accepted:
            acc_end = acc_pos + len(acc_term)
            if acc_pos <= pos and end <= acc_end and acc_term != term_low:
                subsumed = True
                break
        if not subsumed:
            cands = sorted((e for _, e in items), key=lambda e: (-e.confidence, e.customer_id))
            # "Ramesh" can match the customer and a household whose primary is the same
            # customer. That is one person, not an ambiguity: keep a single candidate.
            if len({e.customer_id for e in cands}) == 1:
                cands = [next((e for e in cands if e.matched_by == "household"), cands[0])]
            accepted.append((term_low, pos, cands))

    accepted.sort(key=lambda t: (t[1], t[0]))

    # Merge two mentions pointing to the exact same customer (e.g., name + alias).
    mentions: list[EntityMention] = []
    seen_single_ids: set[int] = set()
    for _term_low, pos, cands in accepted:
        if len(cands) == 1:
            cid = cands[0].customer_id
            if cid in seen_single_ids:
                continue
            seen_single_ids.add(cid)
        mentions.append(
            EntityMention(position=pos, matched_text=cands[0].matched_text, candidates=cands)
        )

    return mentions


def _has_account_owner_cue(text_lower: str, owner: ResolvedEntity) -> bool:
    """Detect linguistic cues indicating 'owner' is the account holder."""
    phrase = re.escape(owner.matched_text.lower())
    cues = (
        rf"\bon\s+{phrase}(?:'s)?\s+(?:account|khata)",
        rf"\bfor\s+{phrase}\b",
        rf"\btoward(?:s)?\s+{phrase}\b",
        rf"{phrase}\s+(?:ke\s+khate|ke\s+account|ka\s+khata|account\s+lo|ki|ku|के\s+खाते|खाते\s+में)",
        rf"{phrase}\s+(?:ఖాతాలో|ఖాతాకు|ఖాతా|కోసం)",
    )
    return any(re.search(pat, text_lower) for pat in cues)


def _format_disambiguation_options(candidates: list[ResolvedEntity]) -> list[str]:
    lower_names = [c.customer_name.strip().lower() for c in candidates]
    has_duplicate_names = len(set(lower_names)) < len(lower_names)
    if has_duplicate_names:
        return [f"{c.customer_name} ({c.customer_code})" for c in candidates]
    return [c.customer_name for c in candidates]


def disambiguate_command_entities(
    db: Session,
    *,
    store_id: int,
    normalized_text: str,
    kind: str | None,
    mentions: list[EntityMention],
) -> ResolutionOutcome:
    """Resolve unambiguous single customer or household-owner + member actor pair."""
    if not mentions:
        return ResolutionOutcome(status="none")

    # If any mention maps to 2+ distinct customers (duplicate name or shared alias), require choice.
    for mention in mentions:
        if len(mention.candidates) > 1:
            return ResolutionOutcome(
                status="ambiguous",
                candidates=mention.candidates,
                options=_format_disambiguation_options(mention.candidates),
                reason=f"Multiple customers match '{mention.matched_text}'.",
            )

    resolved = [m.candidates[0] for m in mentions]
    if len(resolved) == 1:
        only = resolved[0]
        hh_id = only.household_id if only.household_role == "primary" else None
        hh_name = only.household_name if hh_id is not None else None
        if only.matched_by == "household":
            hh_id = only.household_id
            hh_name = only.household_name
        return ResolutionOutcome(
            status="resolved",
            account_customer=only,
            actor_customer=None,
            household_id=hh_id,
            household_name=hh_name,
            candidates=resolved,
        )

    if len(resolved) == 2:
        first, second = resolved[0], resolved[1]
        text_lower = normalized_text.lower()
        # Check if they share the same household where one is primary or explicitly marked owner.
        if first.household_id is not None and first.household_id == second.household_id:
            owner: ResolvedEntity | None = None
            actor: ResolvedEntity | None = None
            if second.household_role == "primary" and first.household_role != "primary":
                owner, actor = second, first
            elif first.household_role == "primary" and second.household_role != "primary":
                owner, actor = first, second
            elif _has_account_owner_cue(text_lower, second):
                owner, actor = second, first
            elif _has_account_owner_cue(text_lower, first):
                owner, actor = first, second

            if owner is not None and actor is not None:
                if kind == "credit" and not actor.can_make_purchases:
                    return ResolutionOutcome(
                        status="permission_denied",
                        account_customer=owner,
                        actor_customer=actor,
                        household_id=owner.household_id,
                        household_name=owner.household_name,
                        reason=f"{actor.customer_name} cannot make household purchases.",
                    )
                if kind == "payment" and not actor.can_make_payments:
                    return ResolutionOutcome(
                        status="permission_denied",
                        account_customer=owner,
                        actor_customer=actor,
                        household_id=owner.household_id,
                        household_name=owner.household_name,
                        reason=f"{actor.customer_name} cannot make household payments.",
                    )
                return ResolutionOutcome(
                    status="resolved",
                    account_customer=owner,
                    actor_customer=actor,
                    household_id=owner.household_id,
                    household_name=owner.household_name,
                    candidates=resolved,
                )

    return ResolutionOutcome(
        status="ambiguous",
        candidates=resolved,
        options=_format_disambiguation_options(resolved),
        reason="Multiple customers mentioned without clear household ownership.",
    )


# ---------------------------------------------------------------------------
# Phase 3: Store-scoped product, alias, and unit resolution
# ---------------------------------------------------------------------------

UNIT_TOKEN_ALIASES: dict[str, str] = {
    "pc": "pcs",
    "pcs": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "nos": "pcs",
    "पीस": "pcs",
    "పీస్": "pcs",
    "పీసులు": "pcs",
    "dz": "dz",
    "dozen": "dz",
    "dozens": "dz",
    "दर्जन": "dz",
    "డజన్": "dz",
    "kg": "kg",
    "kgs": "kg",
    "kilo": "kg",
    "kilos": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "किलो": "kg",
    "కిలో": "kg",
    "కిలోలు": "kg",
    "కిలోల": "kg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "ग्राम": "g",
    "గ్రాము": "g",
    "గ్రాములు": "g",
    "గ్రాముల": "g",
    "l": "L",
    "ltr": "L",
    "ltrs": "L",
    "litre": "L",
    "litres": "L",
    "liter": "L",
    "liters": "L",
    "लीटर": "L",
    "లీటర్": "L",
    "లీటర్లు": "L",
    "లీటర్ల": "L",
    "ml": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "milliliter": "ml",
    "మిల్లీలీటర్": "ml",
    "pkt": "pkt",
    "pkts": "pkt",
    "packet": "pkt",
    "packets": "pkt",
    "पैकेट": "pkt",
    "ప్యాకెట్": "pkt",
    "ప్యాకెట్లు": "pkt",
    "ప్యాకెట్ల": "pkt",
    "btl": "btl",
    "bottle": "btl",
    "bottles": "btl",
    "बोतल": "btl",
    "బాటిల్": "btl",
    "box": "box",
    "boxes": "box",
    "బాక్స్": "box",
    "bag": "bag",
    "bags": "bag",
    "बोरी": "bag",
    "బస్తా": "bag",
    "బస్తాలు": "bag",
}


@dataclass(frozen=True)
class ResolvedProduct:
    product_id: int
    product_name: str
    product_code: str
    primary_unit_id: int
    primary_unit_code: str
    primary_unit_name: str
    current_stock_milli: int
    reorder_level_milli: int
    purchase_price_paise: int
    selling_price_paise: int
    matched_by: str
    matched_text: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "product_code": self.product_code,
            "primary_unit_id": self.primary_unit_id,
            "primary_unit_code": self.primary_unit_code,
            "matched_by": self.matched_by,
            "matched_text": self.matched_text,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class ProductMention:
    position: int
    matched_text: str
    candidates: list[ResolvedProduct] = field(default_factory=list)


def scan_command_products(
    db: Session, store_id: int, normalized_text: str
) -> list[ProductMention]:
    """Scan normalized text for active products by name, code, SKU, barcode, and aliases."""
    from app.models.inventory import Product, ProductAlias, Unit

    text_lower = normalized_text.lower()
    products = {
        p.id: p
        for p in db.execute(
            select(Product)
            .where(Product.store_id == store_id, Product.status == "active")
            .order_by(Product.id)
        ).scalars()
    }
    units = {
        u.id: u
        for u in db.execute(select(Unit).where(Unit.store_id == store_id)).scalars()
    }
    aliases = [
        (a, products[a.product_id])
        for a in db.execute(
            select(ProductAlias).where(ProductAlias.store_id == store_id).order_by(ProductAlias.id)
        ).scalars()
        if a.product_id in products
    ]

    term_entries: dict[str, list[tuple[int, ResolvedProduct]]] = {}

    def add_prod_term(term: str, prod: Product, matched_by: str, conf: float) -> None:
        t_low = " ".join(term.strip().lower().split())
        if not t_low:
            return
        positions = find_phrase_positions(text_lower, t_low)
        if not positions:
            return
        u = units.get(prod.primary_unit_id)
        ent = ResolvedProduct(
            product_id=prod.id,
            product_name=prod.name,
            product_code=prod.product_code,
            primary_unit_id=prod.primary_unit_id,
            primary_unit_code=u.code if u else "",
            primary_unit_name=u.name if u else "",
            current_stock_milli=prod.current_stock_milli,
            reorder_level_milli=prod.reorder_level_milli,
            purchase_price_paise=prod.purchase_price_paise,
            selling_price_paise=prod.selling_price_paise,
            matched_by=matched_by,
            matched_text=term.strip(),
            confidence=conf,
        )
        bucket = term_entries.setdefault(t_low, [])
        if not any(existing.product_id == ent.product_id for _, existing in bucket):
            bucket.append((positions[0], ent))
        else:
            for i, (old_pos, old_ent) in enumerate(bucket):
                if old_ent.product_id == ent.product_id and ent.confidence > old_ent.confidence:
                    bucket[i] = (min(old_pos, positions[0]), ent)

    for prod in products.values():
        add_prod_term(prod.name, prod, "name", 1.0)
        if prod.product_code:
            add_prod_term(prod.product_code, prod, "code", 1.0)
        if prod.sku:
            add_prod_term(prod.sku, prod, "sku", 1.0)
        if prod.barcode:
            add_prod_term(prod.barcode, prod, "barcode", 1.0)

    for alias_row, prod in aliases:
        add_prod_term(alias_row.alias, prod, "alias", 0.95)

    ordered_terms = sorted(term_entries.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    accepted: list[tuple[str, int, list[ResolvedProduct]]] = []
    for term_low, items in ordered_terms:
        pos = min(p for p, _ in items)
        end = pos + len(term_low)
        subsumed = False
        for acc_term, acc_pos, _acc_cands in accepted:
            acc_end = acc_pos + len(acc_term)
            if acc_pos <= pos and end <= acc_end and acc_term != term_low:
                subsumed = True
                break
        if not subsumed:
            cands = sorted((e for _, e in items), key=lambda e: (-e.confidence, e.product_id))
            accepted.append((term_low, pos, cands))

    accepted.sort(key=lambda t: (t[1], t[0]))
    mentions: list[ProductMention] = []
    seen_single_ids: set[int] = set()
    for _term_low, pos, cands in accepted:
        if len(cands) == 1:
            pid = cands[0].product_id
            if pid in seen_single_ids:
                continue
            seen_single_ids.add(pid)
        mentions.append(
            ProductMention(position=pos, matched_text=cands[0].matched_text, candidates=cands)
        )
    return mentions


def scan_command_units(db: Session, store_id: int, normalized_text: str) -> list[dict[str, Any]]:
    """Detect configured unit tokens (including English/Hindi/Telugu/Tenglish aliases)."""
    from app.models.inventory import Unit
    from app.repositories import inventory_repo

    inventory_repo.ensure_default_units(db, store_id)
    store_units = list(
        db.execute(
            select(Unit).where(Unit.store_id == store_id, Unit.status == "active")
        ).scalars()
    )
    by_code_ci = {u.code.lower(): u for u in store_units}
    text_lower = normalized_text.lower()
    hits_by_unit_id: dict[int, tuple[int, dict[str, Any]]] = {}

    def record_unit(unit: Unit, pos: int, tok: str) -> None:
        if unit.id not in hits_by_unit_id or pos < hits_by_unit_id[unit.id][0]:
            hits_by_unit_id[unit.id] = (
                pos,
                {
                    "unit_id": unit.id,
                    "unit_code": unit.code,
                    "unit_name": unit.name,
                    "matched_text": tok,
                },
            )

    # Check known localized aliases first
    for alias_tok, target_code in UNIT_TOKEN_ALIASES.items():
        unit_obj = by_code_ci.get(target_code.lower())
        if unit_obj is None:
            continue
        for pos in find_phrase_positions(text_lower, alias_tok):
            # Guard 1-char codes ("g", "l") so standalone letters do not false-trigger.
            if len(alias_tok) == 1 and pos > 0:
                prev_chunk = text_lower[max(0, pos - 6) : pos].strip()
                if not prev_chunk or not prev_chunk[-1].isdigit():
                    continue
            record_unit(unit_obj, pos, alias_tok)

    # Also check custom store units by code/name
    for u in store_units:
        for tok in (u.code, u.name):
            t_low = tok.strip().lower()
            if len(t_low) >= 2:
                for pos in find_phrase_positions(text_lower, t_low):
                    record_unit(u, pos, tok)

    ordered = sorted(hits_by_unit_id.values(), key=lambda x: x[0])
    return [item for _, item in ordered]
