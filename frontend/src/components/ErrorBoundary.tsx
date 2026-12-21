import { Component, type ErrorInfo, type ReactNode } from 'react'

interface ErrorBoundaryProps {
  children: ReactNode
}

interface ErrorBoundaryState {
  error: Error | null
}

/**
 * Catches render errors in any page so a single broken view does not blank
 * the whole console. Offers a retry that remounts the subtree.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Keep the stack visible in the browser console for debugging.
    console.error('AgentRun UI render error:', error, info)
  }

  private reset = () => {
    this.setState({ error: null })
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="card">
        <div className="alert alert-danger">
          <strong>页面渲染出错</strong>
          <div className="small" style={{ marginTop: 6 }}>
            {error.message || String(error)}
          </div>
        </div>
        <div className="actions-row">
          <button className="btn btn-primary" onClick={this.reset}>
            重试
          </button>
          <button
            className="btn"
            onClick={() => {
              window.location.href = '/'
            }}
          >
            返回任务总览
          </button>
        </div>
      </div>
    )
  }
}
