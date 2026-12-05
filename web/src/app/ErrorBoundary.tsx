import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {LifeBuoy} from 'lucide-react';
import {Component, type ErrorInfo, type ReactNode} from 'react';

interface Props {
  children: ReactNode;
  /** Changing this key (e.g. the route) clears a caught error. */
  resetKey?: string;
  /** Smaller variant inside a page region. */
  compact?: boolean;
}
interface State {
  error: Error | null;
  info: string;
}

/** Catches render errors and offers a calm Korean recovery screen. */
export class ErrorBoundary extends Component<Props, State> {
  override state: State = {error: null, info: ''};

  static getDerivedStateFromError(error: Error): Partial<State> {
    return {error};
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    this.setState({info: info.componentStack ?? ''});
    console.error('[lemory] 화면 오류', error);
  }

  override componentDidUpdate(prev: Props): void {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({error: null, info: ''});
  }

  private copy = async () => {
    const e = this.state.error;
    const text = [
      `Lemory 콘솔 오류 · ${new Date().toISOString()}`,
      `주소: ${location.href}`,
      `브라우저: ${navigator.userAgent}`,
      `${e?.name}: ${e?.message}`,
      e?.stack ?? '',
      this.state.info,
    ].join('\n');
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      window.prompt('아래 내용을 복사해 주세요', text);
    }
  };

  override render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className={this.props.compact ? 'lm-crash is-compact' : 'lm-crash'} role="alert">
        <EmptyState
          icon={<Icon icon={LifeBuoy} size="lg" />}
          title="화면을 그리다 문제가 생겼어요"
          description="노트와 기억은 안전합니다. 다시 시도해도 같은 문제가 생기면 문제 내용을 복사해 알려 주세요."
          headingLevel={1}
          actions={
            <>
              <Button label="다시 시도" variant="primary" onClick={() => this.setState({error: null, info: ''})} />
              <Button label="문제 내용 복사" onClick={this.copy} />
              {!this.props.compact ? <Button label="새로고침" variant="ghost" onClick={() => location.reload()} /> : null}
            </>
          }
        />
      </div>
    );
  }
}
