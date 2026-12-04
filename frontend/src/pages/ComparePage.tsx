
import { useEffect, useRef, useState } from 'react'
import {
  Alert, Button, Card, Checkbox, Col, Form, Input, InputNumber,
  Progress, Row, Select, Space, Tag, Typography, Upload, message,
} from 'antd'
import {
  ExperimentOutlined, TrophyOutlined, UploadOutlined, ShareAltOutlined,
  LoadingOutlined, CheckCircleFilled, CloseCircleFilled,
} from '@ant-design/icons'
import { compareGenerate, openJobWS, uploadCompareImage } from '../api'
import type { Job } from '../types'
import {
  CompareAnalysisView, CompareExportBar, CompareVideoGrid, COMPARE_BACKEND_LABEL,
  type CompareSlot,
} from '../components/CompareReport'

const { Title, Text } = Typography
const { TextArea } = Input

// 对比顺序：MAGI-2 → Seedance2.0 → Seedance2.5 → 腾讯H3 → 官方H3
const ALL_BACKENDS = ['magi2', 'seedance2', 'seedance25', 'hailuo', 'minimax_h3']

const RATIO_OPTIONS = ['21:9', '16:9', '4:3', '1:1', '3:4', '9:16'].map((v) => ({ value: v, label: v }))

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

  const slots: Record<string, CompareSlot> = job?.result?.slots || {}
  const analysis = job?.result?.analysis
  const backendKeys = Object.keys(slots)
  const showResults = backendKeys.length > 0
  const doneCount = backendKeys.filter((k) => slots[k]?.status === 'success').length

  return (
    <div>
      <div className="page-head">
        <div>
          <Title level={3} style={{ margin: 0 }}>
            <ExperimentOutlined /> 模型对比
          </Title>
          <Text type="secondary">
            同一提示词（可选同一张首帧图）并发投递给多个模型；全部生成完成后由视觉大模型输出五维对比结论，
            结论可一键导出为独立分享报告。
          </Text>
        </div>
      </div>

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
                  options={ALL_BACKENDS.map((k) => ({ label: COMPARE_BACKEND_LABEL[k].name, value: k }))}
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
          <Button type="primary" size="large" icon={<ExperimentOutlined />} loading={submitting} onClick={onSubmit}>
            开始对比生成
          </Button>
        </Form>
      </Card>

      {showResults && (
        <>
          <Row gutter={[16, 16]} style={{ marginBottom: 4 }}>
            {backendKeys.map((backend) => {
              const slot = slots[backend]
              const info = COMPARE_BACKEND_LABEL[backend] || { name: backend, color: '#8b8f9a', short: backend }
              const icon =
                slot.status === 'success' ? <CheckCircleFilled style={{ color: '#52c41a' }} /> :
                slot.status === 'failed' ? <CloseCircleFilled style={{ color: '#ff6b6b' }} /> :
                <LoadingOutlined style={{ color: info.color }} />
              return (
                <Col xs={12} sm={8} md={6} xl={4} key={backend}>
                  <div className="stat-tile">
                    <span className="stat-tile-label">{info.short}</span>
                    <div className="stat-tile-value">
                      {icon}
                      <span>
                        {slot.elapsed_seconds != null && slot.status === 'success'
                          ? `${slot.elapsed_seconds}s`
                          : slot.status === 'failed' ? '失败'
                          : slot.status === 'cancelled' ? '取消'
                          : `${Math.round((slot.progress || 0) * 100)}%`}
                      </span>
                    </div>
                  </div>
                </Col>
              )
            })}
          </Row>

          <Card
            title={<Space><TrophyOutlined style={{ color: '#ffc53d' }} /> 生成进度</Space>}
            extra={<Tag bordered={false}>{doneCount}/{backendKeys.length} 已完成</Tag>}
            style={{ marginBottom: 16 }}
          >
            <Progress
              percent={Math.round((backendKeys.reduce((s, k) => s + (slots[k]?.progress || (slots[k]?.status === 'success' ? 1 : 0)), 0) / Math.max(backendKeys.length, 1)) * 100)}
              status={job?.status === 'failed' ? 'exception' : job?.status === 'success' ? 'success' : 'active'}
            />
          </Card>

          {job?.stage === 'analyzing' && (
            <Alert type="info" showIcon message="所有视频已生成，正在用视觉大模型分析对比结果..." style={{ marginBottom: 16 }} />
          )}

          {analysis && !analysis.error && (
            <Card
              title={<Space><TrophyOutlined style={{ color: '#ffc53d' }} /> AI 对比分析报告</Space>}
              extra={job?.status === 'success' && (
                <Space>
                  <Button size="small" icon={<ShareAltOutlined />} onClick={() => {
                    window.open(`/report/${job.id}`, '_blank')
                  }}>
                    打开分享报告
                  </Button>
                  <CompareExportBar jobId={job.id} result={job.result || {}} />
                </Space>
              )}
              style={{ marginBottom: 16 }}
            >
              <CompareAnalysisView analysis={analysis} slots={slots} />
            </Card>
          )}

          {analysis?.error && (
            <Alert type="warning" showIcon message="对比分析未能生成" description={analysis.error} style={{ marginBottom: 16 }} />
          )}

          <Card title="各模型成片" style={{ marginBottom: 16 }}>
            <div style={{ marginTop: 4 }}>
              <CompareVideoGrid slots={slots} columns={8} />
            </div>
          </Card>
        </>
      )}
    </div>
  )
}
