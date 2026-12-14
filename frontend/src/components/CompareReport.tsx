/**
 * 模型对比报告 —— 共用渲染组件。
 *
 * 既用于站内「模型对比」页 / 任务队列弹窗，也用于独立的分享页 /report/:jobId，
 * 保证同一份 job.result 在两处渲染出完全一致的结论，避免两套 UI 说法不同。
 */
import type { CSSProperties, ReactNode } from 'react'
import {
  Alert, Button, Card, Col, Empty, Row, Space, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  CrownOutlined, DownloadOutlined, CheckCircleFilled, CloseCircleFilled,
  ThunderboltFilled, ClockCircleOutlined, SyncOutlined,
} from '@ant-design/icons'

const { Text, Paragraph, Title } = Typography

export const COMPARE_BACKEND_LABEL: Record<string, { name: string; color: string; short: string }> = {
  hailuo:     { name: '腾讯H3 (EdgeOne)',  color: '#4c8dff', short: '腾讯H3' },
  minimax_h3: { name: '官方H3 (MiniMax)',  color: '#2ec7c9', short: '官方H3' },
  seedance2:  { name: 'Seedance 2.0',      color: '#9d6bff', short: 'Seedance 2.0' },
  seedance25: { name: 'Seedance 2.5',      color: '#f25c9a', short: 'Seedance 2.5' },
  magi2:      { name: 'MAGI-2 (Sand AI)',  color: '#ff9f40', short: 'MAGI-2' },
}

export const COMPARE_DIMENSION_LABEL: Record<string, string> = {
  video_quality: '视频质量',
  character_consistency: '角色形象',
  environment_detail: '环境细节',
  audio: '背景配音',
  generation_time: '耗时长度',
}

/** 每个维度配一个图标，报告里视觉上更好扫读 */
const DIMENSION_ICON: Record<string, ReactNode> = {
  video_quality: <ThunderboltFilled />,
  character_consistency: <CheckCircleFilled />,
  environment_detail: <CheckCircleFilled />,
  audio: <SyncOutlined />,
  generation_time: <ClockCircleOutlined />,
}

/** 用 CSS 变量给卡片注入强调色，样式规则集中在 index.css */
export function accentStyle(color: string): CSSProperties {
  return { '--accent': color } as CSSProperties
}

export type CompareSlot = {
  status: 'pending' | 'running' | 'success' | 'failed' | 'cancelled'
  progress?: number
  message?: string
  video_url?: string
  elapsed_seconds?: number
  /** 仅 magi2：按官方《MAGI-2 提示词指南》优化后的提示词；其它后端收到的仍是原始提示词 */
  optimized_prompt?: string
}

export type CompareAnalysis = {
  overall_winner?: string
  summary?: string
  dimensions?: Record<string, Record<string, string> & { winner?: string }>
  error?: string
} | null

export function compareWinnerLabel(key?: string): string {
  if (!key) return ''
  if (key === 'tie') return '打平'
  return COMPARE_BACKEND_LABEL[key]?.name || key
}

function backendColor(key: string): string {
  return COMPARE_BACKEND_LABEL[key]?.color || '#8b8f9a'
}

/** 把一份 job.result 导出成 JSON 文件（便于归档 / 二次加工） */
export function downloadCompareJson(jobId: string, result: Record<string, any>) {
  const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `compare-report-${jobId.slice(0, 8)}.json`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(a.href)
}

export function buildReportUrl(jobId: string): string {
  return `${location.origin}/report/${jobId}`
}

/** 生成分享链接（独立的公开路由，不需要登录也能打开） */
export async function copyReportLink(jobId: string) {
  const url = buildReportUrl(jobId)
  try {
    await navigator.clipboard.writeText(url)
    message.success('分享链接已复制：' + url)
  } catch {
    message.info('分享链接：' + url)
  }
  return url
}

// ---------------------------------------------------------------- 视频卡片

export function CompareVideoGrid({
  slots,
  columns = 8,
}: {
  slots: Record<string, CompareSlot>
  columns?: 8 | 6 | 12
}) {
  const backendKeys = Object.keys(slots)
  if (backendKeys.length === 0) return <Empty description="暂无对比数据" />

  return (
    <Row gutter={[16, 16]}>
      {backendKeys.map((backend) => {
        const slot = slots[backend]
        const info = COMPARE_BACKEND_LABEL[backend]
        return (
          <Col xs={24} md={12} xl={columns} key={backend}>
            <Card
              className="compare-card"
              style={accentStyle(backendColor(backend))}
              title={
                <span className="compare-card-title">
                  <span className="compare-dot" style={{ background: backendColor(backend) }} />
                  {info?.name || backend}
                </span>
              }
              extra={
                slot.elapsed_seconds != null && (
                  <Tag bordered={false} icon={<ClockCircleOutlined />}>
                    {slot.elapsed_seconds}s
                  </Tag>
                )
              }
            >
              {slot.status === 'success' && slot.video_url ? (
                <video
                  src={slot.video_url}
                  controls
                  playsInline
                  preload="metadata"
                  style={{ width: '100%', borderRadius: 8, background: '#000' }}
                />
              ) : slot.status === 'failed' ? (
                <div className="compare-card-status">
                  <CloseCircleFilled style={{ color: '#ff6b6b', fontSize: 22 }} />
                  <Text type="danger">{slot.message || '生成失败'}</Text>
                </div>
              ) : slot.status === 'cancelled' ? (
                <div className="compare-card-status">
                  <Text type="secondary">已取消</Text>
                </div>
              ) : (
                <div className="compare-card-status">
                  <SyncOutlined spin style={{ color: backendColor(backend), fontSize: 22 }} />
                  <Text type="secondary">
                    {slot.message || '等待中…'}
                  </Text>
                </div>
              )}
              {/* magi2 专属：按官方指南优化后的提示词，生成中/成功/失败任何阶段只要已产出就展示 */}
              {slot.optimized_prompt && (
                <div className="compare-optimized-prompt">
                  <Tag bordered={false} color="orange">已按 MAGI-2 官方指南优化提示词</Tag>
                  <Paragraph
                    type="secondary"
                    style={{ margin: '6px 0 0', fontSize: 12 }}
                    ellipsis={{ rows: 3, expandable: true, symbol: '展开' }}
                  >
                    {slot.optimized_prompt}
                  </Paragraph>
                </div>
              )}
            </Card>
          </Col>
        )
      })}
    </Row>
  )
}

// ---------------------------------------------------------------- 分析报告

export function CompareAnalysisView({
  analysis,
  slots,
  showWinnerVideo = false,
}: {
  analysis: CompareAnalysis
  slots: Record<string, CompareSlot>
  /** 分享页里把冠军成片放大放到结论正下方，一眼就能看到"凭什么赢" */
  showWinnerVideo?: boolean
}) {
  // 分析失败按"没有结论"处理，不向读者抛出内部错误（LLM 405 / 超时等）
  if (!analysis || analysis.error) return null
  const dimensions = analysis.dimensions || {}
  const dimensionKeys = Object.keys(dimensions)
  const backendKeys = Object.keys(slots)
  const winner = analysis.overall_winner
  const winnerSlot = winner && winner !== 'tie' ? slots[winner] : undefined

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {/* 结论主卡 */}
      <div className="report-hero">
        <div className="report-hero-badge">
          <CrownOutlined />
          综合推荐
        </div>
        <Title level={2} className="report-hero-winner">
          {compareWinnerLabel(winner) || '暂无结论'}
        </Title>
        {analysis.summary && (
          <Paragraph className="report-hero-summary">{analysis.summary}</Paragraph>
        )}
        <Space size={8} wrap>
          {backendKeys.map((backend) => (
            <Tag
              key={backend}
              bordered={false}
              color={backend === winner ? 'gold' : undefined}
            >
              {COMPARE_BACKEND_LABEL[backend]?.short || backend}
              {slots[backend]?.elapsed_seconds != null && ` · ${slots[backend].elapsed_seconds}s`}
            </Tag>
          ))}
        </Space>
      </div>

      {showWinnerVideo && winnerSlot?.video_url && (
        <Card
          className="compare-card report-winner-video"
          title={
            <span className="compare-card-title">
              <CrownOutlined style={{ color: '#ffc53d' }} />
              冠军成片 · {compareWinnerLabel(winner)}
            </span>
          }
        >
          <video
            src={winnerSlot.video_url}
            controls
            playsInline
            preload="metadata"
            style={{ width: '100%', borderRadius: 8, background: '#000' }}
          />
        </Card>
      )}

      {/* 维度矩阵：每个维度一行，逐模型给出点评 */}
      <Row gutter={[16, 16]}>
        {dimensionKeys.map((dimKey) => {
          const dim = dimensions[dimKey] || {}
          const dimWinner = (dim as any).winner
          return (
            <Col xs={24} lg={12} key={dimKey}>
              <Card
                className="dimension-card"
                title={
                  <Space size={8}>
                    <span className="dimension-icon">{DIMENSION_ICON[dimKey] || <CheckCircleFilled />}</span>
                    {COMPARE_DIMENSION_LABEL[dimKey] || dimKey}
                  </Space>
                }
                extra={
                  dimWinner && (
                    <Tag color="gold" bordered={false}>
                      {dimWinner === 'tie' ? '本维度打平' : `${compareWinnerLabel(dimWinner)} 更优`}
                    </Tag>
                  )
                }
              >
                <Space direction="vertical" size={10} style={{ width: '100%' }}>
                  {backendKeys.map((backend) => {
                    const text = dim[backend]
                    if (!text) return null
                    return (
                      <div key={backend} className="dimension-row">
                        <Text strong style={{ color: backendColor(backend) }}>
                          {COMPARE_BACKEND_LABEL[backend]?.short || backend}
                        </Text>
                        <Paragraph style={{ margin: 0, opacity: 0.85 }}>{text}</Paragraph>
                      </div>
                    )
                  })}
                </Space>
              </Card>
            </Col>
          )
        })}
      </Row>

      {dimensionKeys.length === 0 && <Empty description="分析结果为空" />}
    </Space>
  )
}

// ---------------------------------------------------------------- 导出条

export function CompareExportBar({ jobId, result }: { jobId: string; result: Record<string, any> }) {
  return (
    <Space wrap>
      <Tooltip title="复制一个无需登录即可打开的独立报告地址">
        <Button onClick={() => copyReportLink(jobId)}>复制分享链接</Button>
      </Tooltip>
      <Button icon={<DownloadOutlined />} onClick={() => downloadCompareJson(jobId, result)}>
        导出 JSON
      </Button>
    </Space>
  )
}
