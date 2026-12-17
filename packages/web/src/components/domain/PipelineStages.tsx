import type { StageRun } from '../../lib/types';
import { formatDuration, rawLabel } from '../../lib/format';
import { stageLabel, stageTone } from '../../lib/statusMap';
import { Banner } from '../ui/Banner';
import { Button } from '../ui/Button';
import { ShaToken } from './CopyButton';
import { PathBreadcrumb } from './PathBreadcrumb';

export interface PipelineStagesProps {
  stages: StageRun[];
  layout?: 'horizontal' | 'vertical';
  activeStageId?: string | null;
  onSelect?: (stageId: string) => void;
  onRetry?: (stageId: string) => void;
  onViewLogs?: (stageId: string) => void;
  showArtifacts?: boolean;
}

function stageMeta(stage: StageRun): string {
  if (stage.status === 'running' && stage.progress?.step !== undefined) {
    return `${stage.progress.step}/${stage.progress.total_steps ?? '?'}`;
  }
  if (stage.duration_s !== null && stage.duration_s !== undefined) {
    return formatDuration(stage.duration_s);
  }
  return '';
}

/** Stage order and count come from the server, never a fixed list. */
export function PipelineStages({
  stages,
  layout = 'horizontal',
  activeStageId,
  onSelect,
  onRetry,
  onViewLogs,
  showArtifacts = false,
}: PipelineStagesProps) {
  if (stages.length === 0) return null;
  const running = stages.find((stage) => stage.status === 'running');
  const activeStage = activeStageId ? stages.find((stage) => stage.id === activeStageId) : null;
  const failed = stages.filter((stage) => stage.status === 'failed');

  return (
    <div className="ds-stages-wrap">
      <div className="ds-stages" data-layout={layout} role="group" aria-label="流水线阶段">
        {stages.map((stage, index) => {
          const tone = stageTone(stage.status);
          const active = stage.id === activeStageId;
          const meta = stageMeta(stage);
          return (
            <button
              key={stage.id}
              type="button"
              className="ds-stage-node"
              data-tone={tone}
              aria-expanded={showArtifacts && onSelect ? active : undefined}
              aria-pressed={onSelect ? active : undefined}
              onClick={() => onSelect?.(stage.id)}
            >
              <span className="ds-sn-ico" aria-hidden="true">
                {index + 1}
              </span>
              <span className="ds-stack" style={{ gap: 1 }}>
                <span className="ds-sn-name">{stage.label ?? rawLabel(stage.id)}</span>
                <span className="ds-sn-meta">
                  {stageLabel(stage.status)}
                  {meta ? ` · ${meta}` : ''}
                </span>
              </span>
            </button>
          );
        })}
      </div>
      <span className="sr-only" aria-live="polite">
        {running ? `阶段 ${running.label ?? running.id} 运行中` : ''}
      </span>

      {failed.map((stage) =>
        stage.error?.message ? (
          <Banner key={`err-${stage.id}`} tone="fail" title={stage.error.message}>
            {stage.error.code ? <span className="ds-small">{stage.error.code}</span> : undefined}
          </Banner>
        ) : null,
      )}

      {showArtifacts && activeStage ? (
        <div className="ds-stage-artifacts">
          {activeStage.artifacts && activeStage.artifacts.length > 0 ? (
            activeStage.artifacts.map((artifact) => (
              <div className="ds-row ds-small" key={`${artifact.name}-${artifact.sha}`}>
                <span>{artifact.name}</span>
                <PathBreadcrumb path={artifact.path} headChars={20} tailChars={24} />
                <ShaToken sha={artifact.sha} copyLabel="复制产物 sha" />
              </div>
            ))
          ) : (
            <span className="ds-muted ds-small">该阶段暂无产物。</span>
          )}
          <div className="ds-row">
            {onViewLogs ? (
              <Button variant="secondary" size="sm" onClick={() => onViewLogs(activeStage.id)}>
                查看日志
              </Button>
            ) : null}
            {onRetry && activeStage.status === 'failed' ? (
              <Button variant="secondary" size="sm" onClick={() => onRetry(activeStage.id)}>
                重试本阶段
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
