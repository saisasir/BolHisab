import React from "react";

/**
 * Last-resort boundary. A render error shows a short message and a reload control
 * instead of a blank page. The error itself is not shown to the user.
 */
export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error, info) {
    // Keep the details for developers without displaying them.
    console.error("BolHisab render error:", error, info && info.componentStack);
  }

  render() {
    if (!this.state.hasError) return this.props.children;
    return (
      <div role="alert" className="error-boundary">
        <h2>Something went wrong on this screen.</h2>
        <p>Reload the page to continue.</p>
        <button type="button" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}
