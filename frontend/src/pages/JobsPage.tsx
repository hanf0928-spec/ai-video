
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Progress, Table, Tag, Typography, Space, Button, Modal, Empty, message, Alert, Descriptions, Tabs, Row, Col, Card, Dropdown } from 'antd'
import { ReloadOutlined, PlayCircleOutlined, DownloadOutlined, StopOutlined, FileSearchOutlined, ThunderboltOutlined, ExperimentOutlined, TrophyOutlined, DownOutlined } from '@ant-design/icons'
import { listJobs, stopJob, activateJob } from '../api'
import type { Job } from '../types'

const { Title, Text, Paragraph } = Typography

const COMPARE_BACKEND_LABEL: Record<string, { name: string; color: string }> = {
  hailuo:     { name: '腾讯H3 (EdgeOne)', color: '#1677ff' },
  minimax_h3: { name: '官方H3 (MiniMax)', color: '#13c2c2' },
  seedance2:  { name: 'Seedance 2.0',     color: '#722ed1' },
  seedance25: { name: 'Seedance 2.5',     color: '#eb2f96' },
  magi2:      { name: 'MAGI-2 (Sand AI)', color: '#fa8c16' },
}
const COMPARE_DIMENSION_LABEL: Record<string, string> = {
  video_quality: '视频质量',
  character_consistency: '角色形象',
  environment_detail: '环境细节',
  audio: '背景配音',
  generation_time: '耗时长度',
}
function compareWinnerLabel(key?: string): string {
  if (!key) return ''
  if (key === 'tie') return '打平'
  return COMPARE_BACKEND_LABEL[key]?.name || key
}

/** 从 result 中拼出一个浏览器可访问的视频 URL（漫画转漫剧 / 剧集渲染）。
 *  后端 result.video_url 形如 "/static/outputs/<project_id>/m2a_xxx/final.mp4"。
 */
function pickVideoUrl(job: Job): string {
  const r: any = job.result || {}
  if (r.video_url && typeof r.video_url === 'string') return r.video_url
  return ''
}

/** 漫画拆解任务：从 result 里取可查看的"报告"数据（整个 result 就是报告）。
 *  有 storyboard / characters / script 中任一字段，即视为有效报告。
 */
function hasAnalysisReport(job: Job): boolean {
  if (job.type !== 'manga_analyze' && job.type !== 'novel_analyze') return false
  const r: any = job.result || {}
  return !!(r.storyboard || r.characters || r.script)
}

export default function JobsPage() {
  const nav = useNavigate()
  const [list, setList] = useState<Job[]>([])
  const [preview, setPreview] = useState<{ visible: boolean; url: string; title: string; codec: string; compatible: boolean }>({
    visible: false, url: '', title: '', codec: '', compatible: true,
  })
  const [reportJob, setReportJob] = useState<Job | null>(null)
  const [compareJob, setCompareJob] = useState<Job | null>(null)
  const [stopTarget, setStopTarget] = useState<Job | null>(null)
  const [stopping, setStopping] = useState(false)
  const [activatingId, setActivatingId] = useState<string | null>(null)

  const load = async () => setList(await listJobs())
  useEffect(() => {
    load()
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [])

  const openPreview = (job: Job, overrideUrl?: string, overrideTitle?: string) => {
    const url = overrideUrl || pickVideoUrl(job)
    if (!url) {
      message.warning('该任务没有可播放的 video_url，可能是旧版产物。请重跑一次任务。')
      return
    }
    // 模型对比任务的单个后端视频不带 codec/兼容性探测字段，直接展示即可
    const r: any = overrideUrl ? {} : (job.result || {})
    const codec: string = (r.video_codec || '').toString()
    const compatible: boolean = r.browser_compatible !== false
    setPreview({
      visible: true,
      url,
      title: overrideTitle || `${job.type} · ${job.id.slice(0, 8)}`,
      codec,
      compatible,
    })
  }

  const confirmStop = async () => {
    if (!stopTarget) return
    setStopping(true)
    try {
      await stopJob(stopTarget.id)
      message.success('已发送停止指令，任务将在下一个检查点终止')
      setStopTarget(null)
      await load()
    } catch (e: any) {
      message.error(e?.message || '停止失败')
    } finally {
      setStopping(false)
    }
  }

  const downloadReportJson = (job: Job) => {
    const name = `analysis-${job.id.slice(0, 8)}.json`
    const blob = new Blob([JSON.stringify(job.result, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = name
    document.body.appendChild(a); a.click(); document.body.removeChild(a)
    URL.revokeObjectURL(a.href)
  }

  const onActivate = async (job: Job) => {
    setActivatingId(job.id)
    try {
      const res = await activateJob(job.id)
      const d = res?.data || {}
      message.success(
        `已启用：新增角色 ${d.characters_created ?? 0} / 场景 ${d.scenes_created ?? 0} / 分镜 ${d.shots_created ?? 0}`,
      )
      await load()
      if (d.episode_id) {
        Modal.confirm({
          title: '启用成功',
          content: '角色/场景已写入「角色与场景」，分镜已写入「分镜工作台」。是否立即前往分镜工作台生成视频片段？',
          okText: '前往分镜工作台',
          cancelText: '稍后再说',
          onOk: () => nav(`/storyboard/${d.episode_id}`),
        })
      }
    } catch (e: any) {
      message.error(e?.message || '启用失败')
    } finally {
      setActivatingId(null)
    }
  }

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Title level={3} style={{ color: '#fff', margin: 0 }}>📋 任务队列</Title>
        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
      </Space>
      <Table
        rowKey="id"
        dataSource={list}
        columns={[
          { title: 'ID', dataIndex: 'id', width: 120, ellipsis: true },
          {
            title: '类型', dataIndex: 'type',
            render: (t) => t === 'manga2anime' ? <Tag color="purple">漫画转漫剧</Tag>
                        : t === 'manga_analyze' ? <Tag color="cyan">漫画拆解</Tag>
                        : t === 'novel_analyze' ? <Tag color="geekblue">小说拆解</Tag>
                        : t === 'episode_render' ? <Tag color="blue">剧集渲染</Tag>
                        : t === 'compare_generate' ? <Tag color="orange">模型对比</Tag>
                        : <Tag>{t}</Tag>,
          },
          {
            title: '状态', dataIndex: 'status',
            render: (s) => {
              const color: any = {
                pending: 'default', running: 'processing', success: 'success',
                failed: 'error', cancelled: 'warning',
              }
              return <Tag color={color[s] || 'default'}>{s}</Tag>
            },
          },
          {
            title: '进度',
            render: (_, r) => (
              <Progress
                percent={Math.round((r.progress || 0) * 100)}
                size="small"
                status={
                  r.status === 'failed' ? 'exception'
                  : r.status === 'cancelled' ? 'exception'
                  : r.status === 'success' ? 'success'
                  : 'active'
                }
              />
            ),
          },
          { title: '阶段', dataIndex: 'stage' },
          { title: '消息', dataIndex: 'message', ellipsis: true },
          {
            title: '时间', dataIndex: 'updated_at',
            render: (t) => new Date(t).toLocaleTimeString(),
          },
          {
            title: '操作', key: 'actions', width: 340, fixed: 'right',
            render: (_, job) => {
              const videoUrl = pickVideoUrl(job)
              const isVideoType = job.type === 'manga2anime' || job.type === 'episode_render'
              const isAnalyzeType = job.type === 'manga_analyze' || job.type === 'novel_analyze'
              const isCompareType = job.type === 'compare_generate'
              const canPlay = job.status === 'success' && !!videoUrl && isVideoType
              const canReport = job.status === 'success' && isAnalyzeType && hasAnalysisReport(job)
              const compareSlots: Record<string, any> = (job.result as any)?.slots || {}
              const canViewCompare = isCompareType && Object.values(compareSlots).some((s: any) => s?.status === 'success')
              const canStop = job.status === 'pending' || job.status === 'running'
              const isActivated = !!(job.result as any)?._activated
              const activatedEpisodeId = (job.result as any)?._activated_episode_id

              return (
                <Space size="small" wrap>
                  {/* 漫画转漫剧 / 剧集渲染 → 查看视频 */}
                  {isVideoType && (
                    <>
                      <Button
                        size="small"
                        type="primary"
                        icon={<PlayCircleOutlined />}
                        disabled={!canPlay}
                        onClick={() => openPreview(job)}
                      >
                        查看
                      </Button>
                      <Button
                        size="small"
                        icon={<DownloadOutlined />}
                        disabled={!canPlay}
                        onClick={() => {
                          const a = document.createElement('a')
                          a.href = videoUrl
                          a.download = ''
                          a.target = '_blank'
                          document.body.appendChild(a); a.click(); document.body.removeChild(a)
                        }}
                      >
                        下载
                      </Button>
                    </>
                  )}

                  {/* 漫画拆解 → 查看报告 / 下载 JSON */}
                  {isAnalyzeType && (
                    <>
                      <Button
                        size="small"
                        type="primary"
                        icon={<FileSearchOutlined />}
                        disabled={!canReport}
                        onClick={() => setReportJob(job)}
                      >
                        查看报告
                      </Button>
                      <Button
                        size="small"
                        icon={<DownloadOutlined />}
                        disabled={!canReport}
                        onClick={() => downloadReportJson(job)}
                      >
                        下载 JSON
                      </Button>
                      {isActivated ? (
                        <Button
                          size="small"
                          onClick={() => activatedEpisodeId && nav(`/storyboard/${activatedEpisodeId}`)}
                        >
                          已启用 · 查看分镜
                        </Button>
                      ) : (
                        <Button
                          size="small"
                          icon={<ThunderboltOutlined />}
                          disabled={!canReport}
                          loading={activatingId === job.id}
                          onClick={() => onActivate(job)}
                        >
                          启用
                        </Button>
                      )}
                    </>
                  )}

                  {/* 模型对比 → 查看视频成品 + 对比分析报告 */}
                  {isCompareType && (
                    <>
                      <Button
                        size="small"
                        type="primary"
                        icon={<ExperimentOutlined />}
                        disabled={!canViewCompare}
                        onClick={() => setCompareJob(job)}
                      >
                        查看对比结果
                      </Button>
                      {canViewCompare && (
                        <Dropdown
                          menu={{
                            items: Object.entries(compareSlots)
                              .filter(([, s]: [string, any]) => s?.status === 'success' && s?.video_url)
                              .map(([backend]) => ({
                                key: backend,
                                label: COMPARE_BACKEND_LABEL[backend]?.name || backend,
                              })),
                            onClick: ({ key }) => {
                              const s = compareSlots[key]
                              openPreview(job, s.video_url, `${COMPARE_BACKEND_LABEL[key]?.name || key} · ${job.id.slice(0, 8)}`)
                            },
                          }}
                        >
                          <Button size="small" icon={<PlayCircleOutlined />}>
                            单独查看成片 <DownOutlined />
                          </Button>
                        </Dropdown>
                      )}
                    </>
                  )}

                  <Button
                    size="small"
                    danger
                    icon={<StopOutlined />}
                    disabled={!canStop}
                    onClick={() => setStopTarget(job)}
                  >
                    停止
                  </Button>
                </Space>
              )
            },
          },
        ]}
        scroll={{ x: 1200 }}
      />

      {/* 视频预览 Modal */}
      <Modal
        open={preview.visible}
        title={`🎬 ${preview.title}`}
        onCancel={() => setPreview({ visible: false, url: '', title: '', codec: '', compatible: true })}
        footer={null}
        width={900}
        destroyOnClose
      >
        {preview.url ? (
          <>
            {!preview.compatible && (
              <Alert
                type="warning"
                showIcon
                style={{ marginBottom: 12 }}
                message={`视频编码 ${preview.codec || 'unknown'} 浏览器不支持播放`}
                description={
                  <div>
                    <div>浏览器 &lt;video&gt; 只认 h264 / hevc / av1 / vp8 / vp9。当前视频用的是 <code>{preview.codec || 'mpeg4'}</code>，播放会黑屏。</div>
                    <div style={{ marginTop: 4 }}>
                      💡 <b>修复方法</b>：在服务器安装带 <code>libx264</code> 的 ffmpeg，然后重跑任务。
                      或者点下方 <b>⬇️ 下载</b> 用本地播放器（VLC / PotPlayer）打开。
                    </div>
                  </div>
                }
              />
            )}
            <video
              src={preview.url}
              controls
              autoPlay
              style={{ width: '100%', background: '#000', borderRadius: 4 }}
            />
            <div style={{ marginTop: 8 }}>
              <Text type="secondary" style={{ fontSize: 12 }}>视频地址：</Text>
              <Text copyable code style={{ fontSize: 12 }}>{preview.url}</Text>
              {preview.codec && (
                <>
                  <Text type="secondary" style={{ fontSize: 12, marginLeft: 12 }}>编码：</Text>
                  <Tag color={preview.compatible ? 'green' : 'orange'}>{preview.codec}</Tag>
                </>
              )}
            </div>
          </>
        ) : (
          <Empty description="没有可播放的视频" />
        )}
      </Modal>

      {/* 漫画拆解报告 Modal */}
      <Modal
        open={!!reportJob}
        title={`📑 漫画拆解报告 · ${reportJob?.id?.slice(0, 8)}`}
        onCancel={() => setReportJob(null)}
        footer={
          <Space>
            <Button icon={<DownloadOutlined />} onClick={() => reportJob && downloadReportJson(reportJob)}>
              下载 JSON
            </Button>
            <Button onClick={() => setReportJob(null)}>关闭</Button>
          </Space>
        }
        width={1000}
        destroyOnClose
      >
        {reportJob && <AnalysisReport result={reportJob.result || {}} />}
      </Modal>

      {/* 模型对比结果 Modal */}
      <Modal
        open={!!compareJob}
        title={`🧪 模型对比结果 · ${compareJob?.id?.slice(0, 8)}`}
        onCancel={() => setCompareJob(null)}
        footer={<Button onClick={() => setCompareJob(null)}>关闭</Button>}
        width={1100}
        destroyOnClose
      >
        {compareJob && <CompareResult job={compareJob} />}
      </Modal>

      {/* 停止确认 Modal */}
      <Modal
        open={!!stopTarget}
        title="停止任务"
        okText="确认停止"
        okButtonProps={{ danger: true, loading: stopping }}
        onOk={confirmStop}
        onCancel={() => setStopTarget(null)}
      >
        <p>确定要停止任务 <code>{stopTarget?.id?.slice(0, 8)}</code> 吗？</p>
        <p style={{ color: '#999', fontSize: 12 }}>
          任务将在下一个进度检查点终止（正在进行的子步骤如图生视频、LLM 调用会被打断）。
        </p>
      </Modal>
    </div>
  )
}

// ---------- 漫画拆解报告组件（嵌入 Modal） ----------
function AnalysisReport({ result }: { result: Record<string, any> }) {
  if (!result || Object.keys(result).length === 0) {
    return <Empty description="报告为空" />
  }

  const chars: any[] = result.characters || []
  const acts: any[] = result.script?.acts || []
  const shots: any[] = result.storyboard || []
  const meta: any = result._meta || {}

  return (
    <>
      {result._fallback && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="LLM 深度剖析未成功，当前为简化兜底版本"
          description={
            <>
              <div>请检查「🔧 模型配置 → 🧠 LLM」API Key，建议用非 reasoning 模型。</div>
              {result._fallback_reason && (
                <div style={{ marginTop: 6, color: '#faad14' }}>
                  <b>错误原因：</b>{result._fallback_reason}
                </div>
              )}
            </>
          }
        />
      )}

      <Tabs
        defaultActiveKey="overview"
        items={[
          {
            key: 'overview', label: '📖 概要',
            children: (
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label="标题">{result.title || '-'}</Descriptions.Item>
                <Descriptions.Item label="类型">{result.genre ? <Tag color="purple">{result.genre}</Tag> : '-'}</Descriptions.Item>
                <Descriptions.Item label="一句话概要">{result.summary || '-'}</Descriptions.Item>
                <Descriptions.Item label="整体氛围">{result.tone || '-'}</Descriptions.Item>
                <Descriptions.Item label="BGM 建议">{result.bgm_hint || '-'}</Descriptions.Item>
                <Descriptions.Item label="制作备注">{result.notes || '-'}</Descriptions.Item>
                <Descriptions.Item label="统计">
                  页 {meta.page_count ?? '?'} / 格 {meta.panel_count ?? '?'} / 角色聚类 {meta.character_cluster_count ?? '?'}
                </Descriptions.Item>
              </Descriptions>
            ),
          },
          {
            key: 'chars', label: `👥 角色 (${chars.length})`,
            children: chars.length === 0 ? <Empty /> : (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 12 }}>
                {chars.map((c, i) => (
                  <div key={i} style={{ border: '1px solid #303030', padding: 12, borderRadius: 6 }}>
                    <Space><Text strong>{c.name}</Text>{c.role && <Tag color={c.role.includes('主') ? 'red' : 'blue'}>{c.role}</Tag>}</Space>
                    <div style={{ fontSize: 12, color: '#aaa', marginTop: 6, lineHeight: 1.8 }}>
                      {c.appearance && <div>👤 外貌：{c.appearance}</div>}
                      {c.costume && <div>👗 服装：{c.costume}</div>}
                      {c.personality && <div>💭 性格：{c.personality}</div>}
                      {c.voice_tone && <div>🎙 声线：{c.voice_tone}</div>}
                    </div>
                  </div>
                ))}
              </div>
            ),
          },
          {
            key: 'script', label: `🎭 剧本 (${acts.length})`,
            children: acts.length === 0 ? <Empty /> : (
              <Table
                size="small" pagination={false} rowKey={(_, i) => i!.toString()}
                dataSource={acts}
                columns={[
                  { title: '段落', dataIndex: 'name', width: 160, render: (v) => <Tag color="geekblue">{v}</Tag> },
                  { title: '分格范围', dataIndex: 'panels_range', width: 120, render: (v) => v ? `${v[0]} - ${v[1]}` : '-' },
                  { title: '剧情概要', dataIndex: 'summary' },
                ]}
              />
            ),
          },
          {
            key: 'shots', label: `🎬 分镜 (${shots.length})`,
            children: shots.length === 0 ? <Empty /> : (
              <div style={{ maxHeight: 500, overflow: 'auto' }}>
                {shots.map((s: any) => (
                  <div key={s.index} style={{ border: '1px solid #303030', padding: 10, borderRadius: 6, marginBottom: 10 }}>
                    <Space wrap style={{ marginBottom: 6 }}>
                      <Tag color="gold">#{s.index}</Tag>
                      {s.timecode && <Tag>{s.timecode}</Tag>}
                      {s.shot_type && <Tag color="purple">{s.shot_type}</Tag>}
                      {s.camera_motion && <Tag color="cyan">{s.camera_motion}</Tag>}
                      {s.environment?.time_of_day && <Tag color="blue">{s.environment.time_of_day}</Tag>}
                    </Space>
                    <div style={{ display: 'flex', gap: 10 }}>
                      {s.panel_image_url && (
                        <img
                          src={s.panel_image_url} alt=""
                          style={{ width: 140, flexShrink: 0, borderRadius: 4, background: '#000', objectFit: 'contain' }}
                        />
                      )}
                      <div style={{ flex: 1, fontSize: 12, lineHeight: 1.8 }}>
                        {s.environment && (
                          <div>🌍 {[s.environment.location, s.environment.weather, s.environment.lighting, s.environment.details].filter(Boolean).join(' / ')}</div>
                        )}
                        {(s.characters_in_shot || []).map((ch: any, i: number) => (
                          <div key={i}>
                            👤 <b>{ch.name}</b> {ch.costume && <>· 👗 {ch.costume}</>} {ch.action && <>· 🎬 {ch.action}</>} {ch.expression && <>· 😊 {ch.expression}</>} {ch.emotion && <Tag color="volcano">{ch.emotion}</Tag>}
                          </div>
                        ))}
                        {s.dialogue && <div>💬 {s.speaker ? `${s.speaker}：` : ''}{s.dialogue}</div>}
                        {s.sfx && <div>🔊 {s.sfx}</div>}
                        {s.image_prompt && <Paragraph type="secondary" style={{ fontSize: 11, margin: '4px 0 0' }} ellipsis={{ rows: 2, expandable: true }}>🖼 {s.image_prompt}</Paragraph>}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ),
          },
          {
            key: 'raw', label: '🧾 原始 JSON',
            children: (
              <pre style={{ maxHeight: 500, overflow: 'auto', background: '#1a1a1a', color: '#ddd', padding: 12, borderRadius: 4, fontSize: 12 }}>
                {JSON.stringify(result, null, 2)}
              </pre>
            ),
          },
        ]}
      />
    </>
  )
}

// ---------- 模型对比结果组件（嵌入 Modal）：视频成品 + AI 对比分析报告 ----------
function CompareResult({ job }: { job: Job }) {
  const result: any = job.result || {}
  const slots: Record<string, any> = result.slots || {}
  const analysis = result.analysis
  const backendKeys = Object.keys(slots)
  const dimensionKeys = analysis && !analysis.error ? Object.keys(analysis.dimensions || {}) : []

  if (backendKeys.length === 0) {
    return <Empty description="暂无对比数据" />
  }

  return (
    <>
      <Row gutter={16}>
        {backendKeys.map((backend) => {
          const slot = slots[backend]
          const info = COMPARE_BACKEND_LABEL[backend] || { name: backend, color: '#999' }
          return (
            <Col xs={24} md={12} xl={8} key={backend}>
              <Card
                title={<span style={{ color: info.color }}>{info.name}</span>}
                extra={slot.elapsed_seconds != null && <Tag>耗时 {slot.elapsed_seconds}s</Tag>}
                style={{ marginBottom: 16 }}
                size="small"
              >
                {slot.status === 'success' && slot.video_url ? (
                  <video src={slot.video_url} controls style={{ width: '100%', borderRadius: 4, background: '#000' }} />
                ) : slot.status === 'failed' ? (
                  <Text type="danger">生成失败：{slot.message}</Text>
                ) : (
                  <Text type="secondary">{slot.message || slot.status}</Text>
                )}
              </Card>
            </Col>
          )
        })}
      </Row>

      {analysis && (
        analysis.error ? (
          <Alert type="warning" showIcon message="对比分析未能生成" description={analysis.error} />
        ) : (
          <Card title={<Space><TrophyOutlined style={{ color: '#faad14' }} /> AI 对比分析报告</Space>} size="small">
            <Alert
              type="success"
              showIcon
              message={`综合推荐：${compareWinnerLabel(analysis.overall_winner)}`}
              description={analysis.summary}
              style={{ marginBottom: 16 }}
            />
            <Descriptions bordered column={1} size="small">
              {dimensionKeys.map((dimKey) => {
                const dim = analysis.dimensions[dimKey] || {}
                return (
                  <Descriptions.Item
                    key={dimKey}
                    label={
                      <Space>
                        {COMPARE_DIMENSION_LABEL[dimKey] || dimKey}
                        {dim.winner && <Tag color="gold">{compareWinnerLabel(dim.winner)} 更优</Tag>}
                      </Space>
                    }
                  >
                    <Space direction="vertical" style={{ width: '100%' }}>
                      {backendKeys.map((backend) => (
                        dim[backend] ? (
                          <Paragraph key={backend} style={{ margin: 0 }}>
                            <Text strong style={{ color: COMPARE_BACKEND_LABEL[backend]?.color }}>
                              {COMPARE_BACKEND_LABEL[backend]?.name || backend}：
                            </Text>
                            {dim[backend]}
                          </Paragraph>
                        ) : null
                      ))}
                    </Space>
                  </Descriptions.Item>
                )
              })}
            </Descriptions>
          </Card>
        )
      )}
    </>
  )
}
