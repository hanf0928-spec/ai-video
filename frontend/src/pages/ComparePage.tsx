
import { useEffect, useRef, useState } from 'react'
import {
  Button, Card, Checkbox, Col, Form, Input, InputNumber, Progress,
  Row, Select, Space, Typography, Upload, message,
} from 'antd'
import { ExperimentOutlined, UploadOutlined } from '@ant-design/icons'
import { compareGenerate, openJobWS, uploadCompareImage } from '../api'
import type { Job } from '../types'

const { Title, Text } = Typography
const { TextArea } = Input

const BACKEND_LABEL: Record<string, { name: string; color: string }> = {
  hailuo: { name: '海螺 03 (H3 / MiniMax)', color: '#1677ff' },
  magi2: { name: 'MAGI-2 (Sand AI)', color: '#722ed1' },
}

const RATIO_OPTIONS = ['21:9', '16:9', '4:3', '1:1', '3:4', '9:16'].map((v) => ({ value: v, label: v }))

type SlotState = {
  backend: string
  job?: Job
  progress: number
  message?: string
  status: 'pending' | 'running' | 'success' | 'failed' | 'cancelled'
}

export default function ComparePage() {
  const [form] = Form.useForm()
  const [imagePath, setImagePath] = useState<string | null>(null)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [slots, setSlots] = useState<Record<string, SlotState>>({})
  const wsRefs = useRef<Record<string, WebSocket>>({})

  useEffect(() => () => {
    Object.values(wsRefs.current).forEach((ws) => ws.close())
  }, [])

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

    Object.values(wsRefs.current).forEach((ws) => ws.close())
    wsRefs.current = {}

    const initSlots: Record<string, SlotState> = {}
    backends.forEach((b) => {
      initSlots[b] = { backend: b, progress: 0, status: 'pending', message: '提交中...' }
    })
    setSlots(initSlots)
    setSubmitting(true)
    try {
      const jobs: Job[] = await compareGenerate({
        prompt: values.prompt,
        image_path: imagePath,
        duration: values.duration || 5,
        aspect_ratio: values.aspect_ratio || '16:9',
        backends,
      })
      // 后端按 body.backends 顺序逐个创建 Job，返回顺序与 backends 一一对应
      jobs.forEach((job, idx) => {
        const backend = backends[idx]
        setSlots((p) => ({ ...p, [backend]: { ...p[backend], job, status: job.status as any } }))
        const ws = openJobWS(job.id, (snap) => {
          setSlots((p) => ({
            ...p,
            [backend]: {
              ...p[backend],
              progress: snap.progress ?? p[backend]?.progress ?? 0,
              message: snap.message,
              status: snap.status,
              job: { ...(p[backend]?.job || job), ...snap },
            },
          }))
          if (snap.status === 'success') {
            message.success(`${BACKEND_LABEL[backend]?.name || backend} 生成完成`)
          } else if (snap.status === 'failed') {
            message.error(`${BACKEND_LABEL[backend]?.name || backend} 生成失败：${snap.message || ''}`)
          }
        })
        wsRefs.current[backend] = ws
      })
    } catch (e: any) {
      message.error(e.message || '提交失败')
      setSlots({})
    } finally {
      setSubmitting(false)
    }
  }

  const hasSlots = Object.keys(slots).length > 0

  return (
    <div style={{ maxWidth: 1200 }}>
      <Title level={3} style={{ color: '#fff' }}>
        <ExperimentOutlined /> 模型对比（H3 vs MAGI-2）
      </Title>
      <Text type="secondary">同一个提示词（可选同一张首帧参考图）同时投递给两个模型并发推理，结果并排展示，方便直观对比效果。</Text>

      <Card style={{ marginTop: 16, marginBottom: 16 }}>
        <Form form={form} layout="vertical" initialValues={{ duration: 5, aspect_ratio: '16:9', backends: ['hailuo', 'magi2'] }}>
          <Form.Item label="提示词" name="prompt" rules={[{ required: true, message: '请输入提示词' }]}>
            <TextArea rows={4} placeholder="输入视频生成提示词，两个模型会使用完全相同的提示词同时生成，便于对比效果" />
          </Form.Item>
          <Row gutter={16}>
            <Col xs={24} sm={8}>
              <Form.Item label="时长（秒）" name="duration" extra="各后端会各自夹到允许范围：海螺03 4~15s，MAGI-2 4~30s">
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
                  options={[
                    { label: BACKEND_LABEL.hailuo.name, value: 'hailuo' },
                    { label: BACKEND_LABEL.magi2.name, value: 'magi2' },
                  ]}
                />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item label="首帧参考图（可选，两模型将各自作为图生视频首帧使用）">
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

      {hasSlots && (
        <Row gutter={16}>
          {Object.values(slots).map((slot) => {
            const info = BACKEND_LABEL[slot.backend] || { name: slot.backend, color: '#999' }
            const videoUrl = slot.job?.result?.video_url
            return (
              <Col xs={24} md={12} key={slot.backend}>
                <Card
                  title={<span style={{ color: info.color }}>{info.name}</span>}
                  style={{ marginBottom: 16, minHeight: 320 }}
                >
                  {slot.status === 'success' && videoUrl ? (
                    <video src={videoUrl} controls style={{ width: '100%', borderRadius: 4, background: '#000' }} />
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
      )}
    </div>
  )
}
