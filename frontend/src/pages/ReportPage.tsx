/**
 * 模型对比 · 独立分享报告页 /report/:jobId
 *
 * 设计目标：把链接发给同事/客户，打开就是一份自解释的报告，
 * 不出现导航、不需要登录、不依赖站内任何上下文。
 * 数据来自公开只读接口 /api/report/compare/{jobId}（已做字段白名单投影）。
 */
import { useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Alert, Button, Card, Empty, Skeleton, Space, Tag, Tooltip, Typography, message } from 'antd'
import {
  ExperimentOutlined, LinkOutlined, ReloadOutlined, ClockCircleOutlined,
} from '@ant-design/icons'
import { getCompareReport } from '../api'
import {
  CompareAnalysisView, CompareVideoGrid, downloadCompareJson,
} from '../components/CompareReport'

const { Title, Text, Paragraph } = Typography

type Report = {
  job_id: string
  status: string
  created_at?: string | null
  duration?: number | null
  aspect_ratio?: string | null
  backends: string[]
  prompt?: string
  slots: Record<string, any>
  analysis: any
}

const STATUS_LABEL: Record<string, { text: string; color: string }> = {
  pending: { text: '排队中', color: 'default' },
  running: { text: '生成中', color: 'processing' },
  success: { text: '已完成', color: 'success' },
  failed: { text: '生成失败', color: 'error' },
  cancelled: { text: '已取消', color: 'default' },
}

function formatTime(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export default function ReportPage() {
  const { jobId = '' } = useParams()
  const [data, setData] = useState<Report | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await getCompareReport(jobId))
    } catch (e: any) {
      const raw = e?.message || ''
      // 404 是"链接失效/不存在"，不需要把底层报错原样抛给读者
      setError(/404/.test(raw) ? '报告不存在、已删除，或该任务不是模型对比任务。' : raw || '报告加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (jobId) load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])

  const slots = data?.slots || {}
  const analysis = data?.analysis
  const statusMeta = data ? STATUS_LABEL[data.status] || { text: data.status, color: 'default' } : null

  const meta = useMemo(() => {
    if (!data) return []
    const items: { label: string; value: string }[] = []
    if (data.duration) items.push({ label: '时长', value: `${data.duration}s` })
    if (data.aspect_ratio) items.push({ label: '比例', value: data.aspect_ratio })
    items.push({ label: '模型数', value: `${data.backends?.length || 0} 个` })
    if (data.created_at) items.push({ label: '生成时间', value: formatTime(data.created_at) })
    return items
  }, [data])

  const copyLink = async () => {
    const url = location.href
    try {
      await navigator.clipboard.writeText(url)
      message.success('链接已复制，可直接分享')
    } catch {
      message.info(url)
    }
  }

  return (
    <div className="report-page">
      <div className="report-page-inner">
        {/* 报告头部 */}
        <header className="report-header">
          <div className="report-header-top">
            <Space size={10} align="center">
              <span className="report-brand">
                <ExperimentOutlined /> AI 漫剧工作流
              </span>
              <Text type="secondary">/ 模型对比报告</Text>
            </Space>
            <Space size={8}>
              {statusMeta && <Tag color={statusMeta.color}>{statusMeta.text}</Tag>}
              <Tooltip title="复制当前页面链接">
                <Button size="small" icon={<LinkOutlined />} onClick={copyLink}>分享</Button>
              </Tooltip>
            </Space>
          </div>

          <Title level={1} className="report-title">
            AI 视频模型对比报告
          </Title>

          {meta.length > 0 && (
            <div className="report-meta">
              {meta.map((m) => (
                <span key={m.label} className="report-meta-item">
                  <Text type="secondary">{m.label}</Text>
                  <Text strong>{m.value}</Text>
                </span>
              ))}
              <span className="report-meta-item">
                <Text type="secondary">报告 ID</Text>
                <Text strong code>{jobId.slice(0, 8)}</Text>
              </span>
            </div>
          )}

          {data?.prompt && (
            <div className="report-prompt">
              <Text type="secondary" className="report-prompt-label">提示词</Text>
              <Paragraph className="report-prompt-text">{data.prompt}</Paragraph>
            </div>
          )}
        </header>

        {loading && !data ? (
          <Card><Skeleton active paragraph={{ rows: 8 }} /></Card>
        ) : error ? (
          <Alert
            type="error"
            showIcon
            message="报告加载失败"
            description={error}
            action={
              <Button size="small" icon={<ReloadOutlined />} onClick={load}>重试</Button>
            }
          />
        ) : !data ? (
          <Empty description="报告不存在或已失效" />
        ) : (
          <Space direction="vertical" size={24} style={{ width: '100%' }}>
            {/* 结论优先：先给推荐结论与冠军成片 */}
            {analysis && !analysis.error ? (
              <CompareAnalysisView analysis={analysis} slots={slots} showWinnerVideo />
            ) : analysis?.error ? (
              <Alert type="warning" showIcon message="对比分析未能生成" description={analysis.error} />
            ) : (
              <Alert
                type="info"
                showIcon
                icon={<ClockCircleOutlined />}
                message={data.status === 'success' ? '该任务没有对比结论' : '对比仍在进行中，稍后刷新即可查看完整结论'}
                action={<Button size="small" icon={<ReloadOutlined />} onClick={load}>刷新</Button>}
              />
            )}

            {/* 全部成片 */}
            <section>
              <div className="report-section-head">
                <Title level={4} style={{ margin: 0 }}>各模型成片</Title>
                <Space size={8}>
                  <Text type="secondary">共 {Object.keys(slots).length} 条</Text>
                  <Button size="small" onClick={() => downloadCompareJson(jobId, data as any)}>
                    导出数据
                  </Button>
                </Space>
              </div>
              <div style={{ marginTop: 12 }}>
                <CompareVideoGrid slots={slots} columns={8} />
              </div>
            </section>

            <footer className="report-footer">
              <Text type="secondary">
                本报告由 AI 视觉大模型基于同一提示词下的多模型成片自动生成，结论仅供参考。
              </Text>
            </footer>
          </Space>
        )}
      </div>
    </div>
  )
}
