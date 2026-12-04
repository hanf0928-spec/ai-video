
import { useEffect, useState } from 'react'
import {
  Alert, Badge, Button, Card, Col, Collapse, Divider, Form, Input, InputNumber,
  Row, Select, Space, Switch, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  CheckCircleTwoTone, CloseCircleTwoTone, EyeInvisibleOutlined, EyeTwoTone,
  SaveOutlined, ThunderboltOutlined, ReloadOutlined,
} from '@ant-design/icons'
import { http } from '../api'

const { Title, Text, Paragraph } = Typography

type FieldMeta = { type: 'string' | 'int' | 'float'; secret: boolean; default: any; desc?: string; options?: { value: string; label: string }[] }
type ProviderPublic = {
  provider: string
  enabled: boolean
  config: Record<string, any>
  schema: Record<string, FieldMeta>
  last_tested_at?: string | null
  last_test_ok?: boolean | null
  last_test_message?: string | null
}

const PROVIDER_LABEL: Record<string, { icon: string; name: string; desc: string }> = {
  hailuo:   { icon: '🐧', name: '腾讯 H3 (EdgeOne)', desc: '腾讯 EdgeOne 网关版 H3，支持提速/满血 + IR 版本切换' },
  maas:     { icon: '🎯', name: 'MaaS 平台 (官方H3 / Seedance)', desc: '一份 Key 同时驱动 官方H3、Seedance 2.0、Seedance 2.5（模型 ID 均可配置）' },
  seedance: { icon: '🎬', name: 'Seedance 2 (Ark 直连)', desc: '火山引擎 Ark 直连（旧版，保留兼容）' },
  magi2:    { icon: '🧪', name: 'MAGI-2 (Sand AI)', desc: '多模态参考生成云端 API（1080p，doubao 直连协议）' },
  llm:      { icon: '🧠', name: 'LLM (OpenAI 兼容)', desc: '分镜脚本生成' },
  tts:      { icon: '🔊', name: 'TTS (MiniMax)',    desc: '角色配音合成' },
  comfyui:  { icon: '🎨', name: 'ComfyUI',          desc: '本地推理引擎（无需 Key）' },
  vlm_ocr:  { icon: '👁️',  name: 'VLM OCR (OpenRouter)', desc: '云端视觉大模型 OCR（零本地内存，推荐小内存服务器）' },
}

export default function ModelConfigPage() {
  const [list, setList] = useState<ProviderPublic[]>([])
  const [loading, setLoading] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const r = await http.get('/config/providers')
      setList(r.data?.data || [])
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [])

  return (
    <div style={{ maxWidth: 1100 }}>
      <div className="page-head">
        <div>
          <Title level={3} style={{ margin: 0 }}>模型配置</Title>
          <Text type="secondary">密钥加密入库，仅在本机保存；修改后建议先点「测试连接」</Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
      </div>
      <Alert
        type="warning" showIcon
        message="所有模型 API Key / Endpoint 在此处集中配置。为方便查看，当前 Key 以明文展示；敏感字段在数据库中仍为加密存储。请仅在受信网络 / 本机使用。"
        style={{ marginBottom: 16 }}
      />

      <Row gutter={[16, 16]}>
        {list.map((p) => (
          <Col xs={24} lg={12} key={p.provider}>
            <ProviderCard data={p} onSaved={load} />
          </Col>
        ))}
      </Row>
    </div>
  )
}


function ProviderCard({ data, onSaved }: { data: ProviderPublic; onSaved: () => void }) {
  const [form] = Form.useForm()
  const [enabled, setEnabled] = useState(data.enabled)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const info = PROVIDER_LABEL[data.provider] || { icon: '⚙️', name: data.provider, desc: '' }

  // 方案 B：后端直接返回明文，secret 字段和普通字段一视同仁
  useEffect(() => {
    const initial: Record<string, any> = {}
    for (const [field, meta] of Object.entries(data.schema)) {
      const current = data.config[field]
      initial[field] = current ?? meta.default
    }
    form.setFieldsValue(initial)
    setEnabled(data.enabled)
  }, [data])

  const onSave = async () => {
    try {
      const values = await form.validateFields()
      setSaving(true)
      // 方案 B：secret 字段已全量显示明文，直接全部提交即可。
      // 仅对空字符串的 secret 做 "保持原值" 处理（对应用户主动清空的场景）
      const payload: Record<string, any> = {}
      for (const [field, meta] of Object.entries(data.schema)) {
        const v = values[field]
        if (meta.secret && (v === '' || v == null)) continue
        payload[field] = v
      }
      await http.put(`/config/providers/${data.provider}`, { enabled, config: payload })
      message.success(`${info.name} 已保存`)
      onSaved()
    } catch (e: any) {
      if (e?.errorFields) return
      message.error(e.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const onTest = async () => {
    setTesting(true)
    try {
      const r = await http.post(`/config/providers/${data.provider}/test`)
      if (r.data?.success) {
        message.success(r.data?.message || '连接成功')
      } else {
        message.error(r.data?.message || '连接失败')
      }
      onSaved()
    } finally {
      setTesting(false)
    }
  }

  const renderField = (field: string, meta: FieldMeta) => {
    const label = (
      <Space>
        <span>{field}</span>
        {meta.secret && <Tag color="volcano">secret</Tag>}
        {meta.desc && <Tooltip title={meta.desc}><Text type="secondary">?</Text></Tooltip>}
      </Space>
    )

    if (meta.type === 'int' || meta.type === 'float') {
      return (
        <Form.Item key={field} label={label} name={field}>
          <InputNumber style={{ width: '100%' }} step={meta.type === 'float' ? 0.1 : 1} />
        </Form.Item>
      )
    }

    // 方案 B：secret 字段也直接显示明文，支持点眼睛图标切换可见性
    if (meta.secret) {
      return (
        <Form.Item
          key={field}
          label={label}
          name={field}
          extra={<Text type="warning" style={{ fontSize: 12 }}>❗ 当前显示为明文，请在受信环境中使用</Text>}
        >
          <Input.Password
            placeholder="请填写"
            visibilityToggle={{ visible: true }}
            iconRender={(v) => (v ? <EyeTwoTone /> : <EyeInvisibleOutlined />)}
            autoComplete="off"
          />
        </Form.Item>
      )
    }

    // schema 声明了枚举选项 → 渲染下拉框（如海螺03 的模型版本 variant）
    if (meta.options && meta.options.length > 0) {
      return (
        <Form.Item key={field} label={label} name={field}>
          <Select options={meta.options} />
        </Form.Item>
      )
    }

    return (
      <Form.Item key={field} label={label} name={field}>
        <Input placeholder={String(meta.default ?? '')} />
      </Form.Item>
    )
  }

  const statusTag = data.last_test_ok === null || data.last_test_ok === undefined
    ? <Tag>未测试</Tag>
    : data.last_test_ok
      ? <Tag icon={<CheckCircleTwoTone twoToneColor="#52c41a" />} color="success">可用</Tag>
      : <Tag icon={<CloseCircleTwoTone twoToneColor="#ff4d4f" />} color="error">异常</Tag>

  return (
    <Card
      title={
        <Space>
          <span style={{ fontSize: 18 }}>{info.icon}</span>
          <span>{info.name}</span>
          {statusTag}
        </Space>
      }
      extra={
        <Space>
          <Text type="secondary" style={{ fontSize: 12 }}>启用</Text>
          <Switch checked={enabled} onChange={setEnabled} size="small" />
        </Space>
      }
    >
      <Paragraph type="secondary" style={{ marginTop: -8 }}>{info.desc}</Paragraph>

      <Form form={form} layout="vertical" size="small">
        {Object.entries(data.schema).map(([field, meta]) => renderField(field, meta))}
      </Form>

      {data.last_test_message && (
        <Alert
          type={data.last_test_ok ? 'success' : 'error'}
          message={data.last_test_message}
          style={{ marginBottom: 12 }}
          showIcon
        />
      )}

      <Divider style={{ margin: '12px 0' }} />
      <Space>
        <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={onSave}>保存</Button>
        <Button icon={<ThunderboltOutlined />} loading={testing} onClick={onTest}>测试连接</Button>
      </Space>
    </Card>
  )
}
