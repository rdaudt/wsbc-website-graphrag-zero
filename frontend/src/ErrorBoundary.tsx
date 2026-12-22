import { Component, type ReactNode } from 'react';

type Props = { label: string; children: ReactNode };
type State = { error?: Error };

export class ErrorBoundary extends Component<Props, State> {
  state: State = {};
  static getDerivedStateFromError(error: Error): State { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    return <section className="error-boundary" role="alert">
      <h2>{this.props.label} failed to display</h2>
      <p>{this.state.error.message}</p>
      <button type="button" onClick={() => this.setState({ error: undefined })}>Try again</button>
    </section>;
  }
}
