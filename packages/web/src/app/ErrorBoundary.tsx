import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * Last-resort boundary: a rendering bug must not leave a blank page.
 *
 * The error text is shown locally (it may name a field or a URL) but is never
 * sent anywhere and never includes API tokens by construction: the client keeps
 * them out of messages.
 */
export class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Console only; no telemetry and no network call.
    console.error('Studio UI crashed', error, info.componentStack);
  }

  override render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className="distill-studio-root">
        <div className="ds-main" style={{ padding: 24 }}>
          <Card>
            <CardHead title="界面出现异常" />
            <Banner tone="fail" title="这一页渲染失败" live="alert">
              <span className="ds-small">{error.message}</span>
            </Banner>
            <p className="ds-small ds-muted">
              可以重试渲染；如果问题持续，请查看浏览器控制台中的堆栈。
            </p>
            <div className="ds-row">
              <Button variant="primary" onClick={() => this.setState({ error: null })}>
                重新渲染
              </Button>
              <Button variant="secondary" onClick={() => window.location.reload()}>
                重新加载页面
              </Button>
            </div>
          </Card>
        </div>
      </div>
    );
  }
}
