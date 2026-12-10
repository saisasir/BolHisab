import React from "react";
import defaultI18n from "./i18n";

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, info) {
    console.error("BolHisab render error:", error, info && info.componentStack);
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    const t = (key) => defaultI18n.t(`common:${key}`);
    return (
      <div role="alert" className="error-boundary">
        <h2>{t("errorBoundaryTitle")}</h2>
        <p>{t("errorBoundarySubtitle")}</p>
        <button type="button" onClick={() => window.location.reload()}>
          {t("reload")}
        </button>
      </div>
    );
  }
}
