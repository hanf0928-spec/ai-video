
import { useEffect, useRef, useState } from 'react'
import {
  Alert, Button, Card, Checkbox, Col, Descriptions, Form, Input, InputNumber,
  Progress, Row, Select, Space, Tag, Typography, Upload, message,
} from 'antd'
import { ExperimentOutlined, TrophyOutlined, UploadOutlined } from '@ant-design/icons'
import { compareGenerate, openJobWS, uploadCompareImage } from '../api'
import type { Job } from '../types'

const { Title, Text, Paragraph } = Typography
const { TextArea } = Input

const BACKEND_LABEL: Record<string, { name: string; color: string }> = {
  hailuo:     { name: '腾讯H3 (EdgeOne)',  color: '#1677ff' },
  minimax_h3: { name: '官方H3 (MiniMax)',  color: '#13c2c2' },
  seedance2:  { name: 'Seedance 2.0',      color: '#722ed1' },
  seedance25: { name: 'Seedance 2.5',      color: '#eb2f96' },
  magi2:      { name: 'MAGI-2 (Sand AI)',  color: '#fa8c16' },
}

// 对比顺序：MAGI-2 → Seedance2.0 → Seedance2.5 → 腾讯H3 → 官方H3
const ALL_BACKENDS = ['magi2', 'seedance2', 'seedance25', 'hailuo', 'minimax_h3']

const DIMENSION_LABEL: Record<string, string> = {
  video_quality: '视频质量',
  character_consistency: '角色形象',
  environment_detail: '环境细节',
  audio: '背景配音',
  generation_time: '耗时长度',
}

const RATIO_OPTIONS = ['21:9', '16:9', '4:3', '1:1', '3:4', '9:16'].map((v) => ({ value: v, label: v }))

type Slot = {
  status: 'pending' | 'running' | 'success' | 'failed' | 'cancelled'
  progress?: number
  message?: string
  video_url?: string
  elapsed_seconds?: number
}

function winnerLabel(key?: string): string {
  if (!key) return ''
  if (key === 'tie') return '打平'
  return BACKEND_LABEL[key]?.name || key
}

export default function ComparePage() {
  const [form] = Form.useForm()
  const [imagePath, setImagePath] = useState<string | null>(null)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [job, setJob] = useState<Job | null>(null)
  const wsRef = useRef<WebSocket | null>(null)

  useEffect(() => () => { wsRef.current?.close() }, [])

  const onUploadImage = async (file: File) => {
    setUploading(true)
    try {
      const r = await uploadCompareImage(file)
      setImagePath(r.image_path)
      setImagePreview(URL.createObjectURL(file))
      message.success('参考图已上传')
    } catch (e: any) {
      message.error(e.message || '上传失败')
    } finally {
      setUploading(false)
    }
    return false
  }

  const clearImage = () => {
    setImagePath(null)
    setImagePreview(null)
  }

  const onSubmit = async () => {
    const values = await form.validateFields()
    const backends: string[] = values.backends || []
    if (backends.length === 0) {
      message.warning('请至少选择一个模型')
      return
    }

    wsRef.current?.close()
    setJob(null)
    setSubmitting(true)
    try {
      const j: Job = await compareGenerate({
        prompt: values.prompt,
        image_path: imagePath,
        duration: values.duration || 5,
        aspect_ratio: values.aspect_ratio || '16:9',
        backends,
      })
      setJob(j)
      const ws = openJobWS(j.id, (snap) => {
        setJob((prev) => (prev ? { ...prev, ...snap } : ({ id: j.id, ...snap } as Job)))
        if (snap.status === 'success') {
          message.success('对比生成与分析已完成')
        } else if (snap.status === 'failed' && snap.stage !== 'generating') {
          message.error(`任务失败：${snap.message || ''}`)
        }
      })
      wsRef.current = ws
    } catch (e: any) {
      message.error(e.message || '提交失败')
    } finally {
      setSubmitting(false)
    }
  }

  const slots: Record<string, Slot> = job?.result?.slots || {}
  const analysis = job?.result?.analysis
  const backendKeys = Object.keys(slots)
  const showResults = backendKeys.length > 0

  const dimensionKeys = analysis && !analysis.error ? Object.keys(analysis.dimensions || {}) : []

  return (
    <div style={{ maxWidth: 1200 }}>
      <Title level={3} style={{ color: '#fff' }}>
        <ExperimentOutlined /> 模型对比（H3 vs MAGI-2）
      </Title>
      <Text type="secondary">
        同一个提示词（可选同一张首帧参考图）同时投递给多个模型并发推理；全部生成完成后自动调用视觉大模型，
        从视频质量、角色形象、环境细节、背景配音、耗时长度五个维度产出对比分析报告。
      </Text>

      <Card style={{ marginTop: 16, marginBottom: 16 }}>
        <Form form={form} layout="vertical" initialValues={{ duration: 5, aspect_ratio: '16:9', backends: ALL_BACKENDS }}>
          <Form.Item label="提示词" name="prompt" rules={[{ required: true, message: '请输入提示词' }]}>
            <TextArea rows={4} placeholder="输入视频生成提示词，所有选中的模型会使用完全相同的提示词同时生成，便于对比效果" />
          </Form.Item>
          <Row gutter={16}>
            <Col xs={24} sm={8}>
              <Form.Item label="时长（秒）" name="duration" extra="各后端会各自夹到允许范围：腾讯H3/官方H3/Seedance2.0 为 4~15s，Seedance2.5 为 4~30s">
                <InputNumber min={4} max={30} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={8}>
              <Form.Item label="画面比例" name="aspect_ratio">
                <Select options={RATIO_OPTIONS} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={8}>
              <Form.Item label="参与对比模型" name="backends" rules={[{ required: true, message: '至少选择一个模型' }]}>
                <Checkbox.Group
                  options={ALL_BACKENDS.map((k) => ({ label: BACKEND_LABEL[k].name, value: k }))}
                />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item label="首帧参考图（可选，各模型将各自作为图生视频首帧使用）">
            <Space align="center">
              <Upload beforeUpload={(f) => onUploadImage(f)} showUploadList={false} accept="image/*">
                <Button icon={<UploadOutlined />} loading={uploading}>上传参考图</Button>
              </Upload>
              {imagePreview && (
                <Space>
                  <img src={imagePreview} style={{ height: 60, borderRadius: 4 }} />
                  <Button size="small" onClick={clearImage}>移除</Button>
                </Space>
              )}
            </Space>
          </Form.Item>
          <Button type="primary" icon={<ExperimentOutlined />} loading={submitting} onClick={onSubmit}>
            开始对比生成
          </Button>
        </Form>
      </Card>

      {showResults && (
        <>
          <Row gutter={16}>
            {backendKeys.map((backend) => {
              const slot = slots[backend]
              const info = BACKEND_LABEL[backend] || { name: backend, color: '#999' }
              return (
                <Col xs={24} md={12} xl={8} key={backend}>
                  <Card
                    title={<span style={{ color: info.color }}>{info.name}</span>}
                    extra={slot.elapsed_seconds != null && <Tag>耗时 {slot.elapsed_seconds}s</Tag>}
                    style={{ marginBottom: 16, minHeight: 320 }}
                  >
                    {slot.status === 'success' && slot.video_url ? (
                      <video src={slot.video_url} controls style={{ width: '100%', borderRadius: 4, background: '#000' }} />
                    ) : slot.status === 'failed' ? (
                      <Text type="danger">生成失败：{slot.message}</Text>
                    ) : slot.status === 'cancelled' ? (
                      <Text type="secondary">已取消</Text>
                    ) : (
                      <>
                        <Progress percent={Math.round((slot.progress || 0) * 100)} status="active" />
                        <Text type="secondary" style={{ fontSize: 12 }}>{slot.message || '等待中...'}</Text>
                      </>
                    )}
                  </Card>
                </Col>
              )
            })}
          </Row>

          {job?.stage === 'analyzing' && (
            <Alert type="info" showIcon message="所有视频已生成，正在用视觉大模型分析对比结果..." style={{ marginBottom: 16 }} />
          )}

          {analysis && (
            analysis.error ? (
              <Alert type="warning" showIcon message="对比分析未能生成" description={analysis.error} style={{ marginBottom: 16 }} />
            ) : (
              <Card
                title={<Space><TrophyOutlined style={{ color: '#faad14' }} /> AI 对比分析报告</Space>}
                style={{ marginBottom: 16 }}
              >
                <Alert
                  type="success"
                  showIcon
                  message={`综合推荐：${winnerLabel(analysis.overall_winner)}`}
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
                            {DIMENSION_LABEL[dimKey] || dimKey}
                            {dim.winner && <Tag color="gold">{winnerLabel(dim.winner)} 更优</Tag>}
                          </Space>
                        }
                      >
                        <Space direction="vertical" style={{ width: '100%' }}>
                          {backendKeys.map((backend) => (
                            dim[backend] ? (
                              <Paragraph key={backend} style={{ margin: 0 }}>
                                <Text strong style={{ color: BACKEND_LABEL[backend]?.color }}>
                                  {BACKEND_LABEL[backend]?.name || backend}：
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
      )}
    </div>
  )
}
