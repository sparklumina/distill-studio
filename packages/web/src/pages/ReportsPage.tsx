import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState } from '../components/domain/AsyncPanel';
import { MarkdownView } from '../components/domain/MarkdownView';
import { ReportNumbers } from '../components/domain/ReportNumbers';
import { StatusDot } from '../components/domain/StatusDot';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Field, Select } from '../components/ui/Field';
import { SegmentedControl } from '../components/ui/Tabs';
import { useToast } from '../components/ui/Toast';
import { Icon } from '../components/ui/icons';
import { copyText } from '../lib/copy';
import { downloadText, reportFileName } from '../lib/download';
import { formatDateTime, shortSha } from '../lib/format';
import { headingId, parseMarkdown } from '../lib/markdown';
import { listOf } from '../lib/normalise';
import { verdictLabel } from '../lib/statusMap';
import type { ReportDetail, ReportLite } from '../lib/types';
import { useAsync } from '../lib/usePolling';
import { useUrlState } from '../lib/useUrlState';

function reportTone(verdict: string | null | undefined): 'pass' | 'fail' | 'warn' | 'idle' {
  if (verdict === 'pass' || verdict === 'fail' || verdict === 'partial') {
    return verdict === 'partial' ? 'warn' : verdict;
  }
  return 'idle';
}

function safeHref(href: string): string | null {
  if (href.startsWith('/') && !href.startsWith('//')) return href;
  if (/^https?:\/\//.test(href)) return href;
  return null;
}

export function ReportsPage() {
  const { api } = useApp();
  const { get, set } = useUrlState();
  const toast = useToast();

  const reportsState = useAsync((signal) => api.get<unknown>('/api/reports', { signal }), [api]);
  const reports = useMemo(
    () => listOf<ReportLite>(reportsState.data, 'reports'),
    [reportsState.data],
  );

  // `id` is the canonical parameter; the legacy `report` spelling is read
  // and rewritten once, never the other way round.
  const requested = get('id') ?? get('report');
  const missing =
    requested !== null &&
    reports.length > 0 &&
    !reports.some((item) => item.id === requested || item.run_id === requested);
  const fallbackId = reports[0]?.id ?? null;
  const selectedId = requested === null || missing ? fallbackId : requested;

  useEffect(() => {
    if (reports.length === 0 || missing) return;
    if (get('id') !== selectedId || get('report') !== null) {
      set({ id: selectedId, report: null });
    }
  }, [reports, missing, selectedId, set, get]);

  const detailState = useAsync(
    (signal) =>
      selectedId
        ? api.get<ReportDetail>(`/api/reports/${encodeURIComponent(selectedId)}`, { signal })
        : Promise.resolve(null),
    [api, selectedId],
    { enabled: Boolean(selectedId) && reportsState.data !== null },
  );
  const report = detailState.data;
  const [reportTab, setReportTab] = useState<'formatted' | 'source'>('formatted');
  useEffect(() => {
    setReportTab('formatted');
  }, [selectedId]);
  const pending =
    report !== null &&
    (report.markdown.trim() === '' || ['pending', 'queued', 'running'].includes(report.status));

  const listPanel = derivePanelState({
    loading: reportsState.loading,
    error: reportsState.error,
    data: reportsState.data,
    isEmpty: reportsState.data !== null && reports.length === 0,
  });
  const detailPanel = derivePanelState({
    loading: detailState.loading,
    error: detailState.error,
    data: report,
    stale: Boolean(report) && Boolean(detailState.error),
  });

  const copyMarkdown = async () => {
    if (!report) return;
    const ok = await copyText(report.markdown);
    toast.push(
      ok ? '报告 Markdown 已复制。' : '复制失败，请手动选择文本。',
      ok ? 'success' : 'error',
    );
  };

  const downloadMarkdown = () => {
    if (!report) return;
    downloadText(reportFileName(report.run_id), report.markdown, 'text/markdown');
    toast.push('已开始下载报告。');
  };

  const links = (report?.links ?? []).filter((link) => safeHref(link.href) !== null);

  const headings = useMemo(() => {
    if (!report) return [] as Array<{ id: string; level: number; text: string }>;
    const rows: Array<{ id: string; level: number; text: string }> = [];
    parseMarkdown(report.markdown).forEach((block, index) => {
      if (block.type === 'heading' && block.level >= 2) {
        rows.push({ id: headingId(index), level: block.level, text: block.text });
      }
    });
    return rows;
  }, [report]);

  const printReport = () => {
    if (typeof window.print === 'function') window.print();
  };

  return (
    <>
      <PageHeader
        eyebrow="工作台"
        title="报告"
        sub={
          <>
            报告由流水线生成；页面只负责展示，不重新计算数字。
            {reports.length > 0 ? (
              <span className="ds-small ds-muted">{reports.length} 份报告</span>
            ) : null}
          </>
        }
        actions={
          <Button variant="secondary" icon="refresh" onClick={reportsState.reload}>
            刷新列表
          </Button>
        }
      />

      <AsyncPanel
        state={listPanel}
        label="报告列表"
        error={reportsState.error}
        onRetry={reportsState.reload}
        staleAt={reportsState.updatedAt}
        empty={{
          title: '还没有报告',
          reason: '运行结束并生成报告后，这里会列出 Markdown 版本。',
          actionLabel: '查看运行',
          href: '/train',
        }}
      >
        {missing ? (
          <Banner tone="warn" title="未找到该记录，已回到列表" live="status">
            <span className="ds-small">
              报告列表中找不到 <code translate="no">{requested}</code>
              ；先展示第一份报告，可从左侧列表重新选择。
            </span>
          </Banner>
        ) : null}
        <div className="ds-report-select">
          <Field label="选择报告" htmlFor="ds-report-pick">
            <Select
              id="ds-report-pick"
              value={report?.id ?? ''}
              onChange={(event) => set({ id: event.target.value, report: null })}
            >
              {reports.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title || `运行 ${shortSha(item.run_id)}`}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="ds-report-layout">
          <Card padding="tight" className="ds-report-sidebar">
            <CardHead title="全部报告" headingLevel={2} />
            <div className="ds-rlist">
              {reports.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="ds-ritem"
                  aria-current={report?.id === item.id ? 'true' : undefined}
                  onClick={() => set({ id: item.id, report: null })}
                >
                  <span className="ds-row" style={{ justifyContent: 'space-between' }}>
                    <span style={{ fontWeight: 600 }}>
                      {item.title || `运行 ${shortSha(item.run_id)}`}
                    </span>
                    <Badge tone={reportTone(item.verdict)}>
                      {item.verdict ? verdictLabel(item.verdict) : item.status}
                    </Badge>
                  </span>
                  <span className="ds-tiny ds-muted">
                    <code translate="no">{shortSha(item.run_id, 18)}</code> ·{' '}
                    {formatDateTime(item.created_at)}
                  </span>
                </button>
              ))}
            </div>
          </Card>

          <div className="ds-stack" style={{ gap: 16 }}>
            <AsyncPanel
              state={detailPanel}
              label="报告正文"
              error={detailState.error}
              onRetry={detailState.reload}
              staleAt={detailState.updatedAt}
              skeleton="rows"
            >
              {report ? (
                <>
                  <Card>
                    <CardHead
                      title={report.title || `运行 ${shortSha(report.run_id)} 的报告`}
                      sub={
                        <span className="ds-row">
                          <code translate="no">{report.run_id}</code>
                          <StatusDot
                            tone={reportTone(report.verdict)}
                            label={report.verdict ? verdictLabel(report.verdict) : report.status}
                            size="sm"
                          />
                          <span>{formatDateTime(report.created_at)}</span>
                        </span>
                      }
                      actions={
                        <div className="ds-row">
                          <SegmentedControl
                            label="报告视图"
                            value={reportTab}
                            onChange={(value) => setReportTab(value as 'formatted' | 'source')}
                            options={[
                              { id: 'formatted', label: 'Formatted' },
                              { id: 'source', label: 'Markdown 源码' },
                            ]}
                          />
                          <Button variant="ghost" size="sm" icon="copy" onClick={copyMarkdown}>
                            复制 Markdown
                          </Button>
                          <Button variant="secondary" size="sm" icon="file" onClick={printReport}>
                            打印 / PDF
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            icon="download"
                            onClick={downloadMarkdown}
                            disabled={pending}
                            disabledReason="报告将在 gate 阶段完成后生成"
                          >
                            下载 .md
                          </Button>
                        </div>
                      }
                    />
                    {headings.length > 0 && !pending && reportTab === 'formatted' ? (
                      <nav className="ds-report-toc" aria-label="报告目录">
                        <h2>目录</h2>
                        <ul>
                          {headings.map((heading) => (
                            <li key={heading.id} data-level={heading.level}>
                              <a href={`#${heading.id}`}>{heading.text}</a>
                            </li>
                          ))}
                        </ul>
                      </nav>
                    ) : null}
                    {report.numbers && report.numbers.length > 0 ? (
                      <div style={{ marginBottom: 16 }}>
                        <ReportNumbers numbers={report.numbers} />
                      </div>
                    ) : null}
                    {reportTab === 'source' ? (
                      <pre className="ds-codeblock" translate="no">
                        {report.markdown === '' ? '（报告正文尚未生成）' : report.markdown}
                      </pre>
                    ) : pending ? (
                      <Banner tone="warn" title="报告将在 gate 阶段完成后生成">
                        流水线可能仍在写入；稍后刷新，或查看运行日志。
                      </Banner>
                    ) : (
                      <MarkdownView markdown={report.markdown} />
                    )}
                  </Card>

                  <Card>
                    <CardHead title="相关页面" />
                    <div className="ds-row" style={{ flexWrap: 'wrap' }}>
                      <Link
                        className="ds-btn"
                        data-variant="secondary"
                        data-size="sm"
                        to={`/train?run=${encodeURIComponent(report.run_id)}`}
                      >
                        <Icon name="train" size={14} />
                        运行详情
                      </Link>
                      <Link
                        className="ds-btn"
                        data-variant="secondary"
                        data-size="sm"
                        to={`/eval?run=${encodeURIComponent(report.run_id)}`}
                      >
                        <Icon name="eval" size={14} />
                        评测与门禁
                      </Link>
                      {links.map((link) => {
                        const href = safeHref(link.href);
                        if (!href) return null;
                        if (href.startsWith('/')) {
                          return (
                            <Link
                              key={`${link.label}-${href}`}
                              className="ds-btn"
                              data-variant="ghost"
                              data-size="sm"
                              to={href}
                            >
                              {link.label}
                            </Link>
                          );
                        }
                        return (
                          <a
                            key={`${link.label}-${href}`}
                            className="ds-btn"
                            data-variant="ghost"
                            data-size="sm"
                            href={href}
                            target="_blank"
                            rel="noreferrer noopener"
                          >
                            {link.label}
                            <Icon name="external" size={13} />
                          </a>
                        );
                      })}
                    </div>
                    <p className="ds-tiny ds-muted" style={{ marginTop: 10 }}>
                      报告里的链接只允许站内路径与 http(s) 地址。
                    </p>
                  </Card>
                </>
              ) : null}
            </AsyncPanel>
          </div>
        </div>
      </AsyncPanel>
    </>
  );
}
