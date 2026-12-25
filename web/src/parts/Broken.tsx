import { Component, type ReactNode } from 'react'

/** If something in here can't be drawn, say so. Without this, React leaves an empty page. */
export class Broken extends Component<{ children: ReactNode }, { error?: Error }> {
  state: { error?: Error } = {}
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <section className="notice" role="alert">
        <h1>This page has stopped working</h1>
        <p>Everything you entered is still saved in this browser. Loading the page again usually helps.</p>
        <p><button type="button" className="main" onClick={() => window.location.reload()}>Load it again</button></p>
        <p><small>{error.message}</small></p>
      </section>
    )
  }
}
