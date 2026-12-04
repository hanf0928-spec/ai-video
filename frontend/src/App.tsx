
import { Layout, Menu, Tooltip, Typography } from 'antd'
import {
  AppstoreOutlined, FileImageOutlined, PictureOutlined,
  TeamOutlined, SettingOutlined, PlaySquareOutlined, ApiOutlined,
  FileSearchOutlined, ReadOutlined, ExperimentOutlined, GithubOutlined,
} from '@ant-design/icons'
import { Routes, Route, useNavigate, useLocation, Navigate } from 'react-router-dom'
import ProjectsPage from './pages/ProjectsPage'
import ProjectDetailPage from './pages/ProjectDetailPage'
import Manga2AnimePage from './pages/Manga2AnimePage'
import MangaAnalyzePage from './pages/MangaAnalyzePage'
import NovelAnalyzePage from './pages/NovelAnalyzePage'
import StoryboardPage from './pages/StoryboardPage'
import CharactersPage from './pages/CharactersPage'
import JobsPage from './pages/JobsPage'
import SettingsPage from './pages/SettingsPage'
import ModelConfigPage from './pages/ModelConfigPage'
import ComparePage from './pages/ComparePage'
import ReportPage from './pages/ReportPage'

const { Header, Sider, Content } = Layout
const { Text } = Typography

/** 页面元信息：用于顶栏标题 + 侧边栏高亮，集中一处维护避免多处漂移 */
const PAGES: Record<string, { key: string; path: string; title: string; sub: string }> = {
  '/projects':      { key: 'pj',  path: '/projects',      title: '项目',        sub: '按项目组织漫画 / 小说素材与成片' },
  '/manga2anime':   { key: 'm2a', path: '/manga2anime',   title: '漫画转漫剧',  sub: '整本漫画一键拆页 → 分镜 → 成片' },
  '/manga-analyze': { key: 'ma',  path: '/manga-analyze', title: '漫画拆解',    sub: '视觉大模型深度剖析人物、场景与分镜' },
  '/novel-analyze': { key: 'na',  path: '/novel-analyze', title: '小说拆解',    sub: '长文本 → 角色设定 / 剧本 / 分镜表' },
  '/storyboard':    { key: 'sb',  path: '/storyboard',    title: '分镜工作台',  sub: '逐镜生成画面与视频，保持角色一致' },
  '/characters':    { key: 'ch',  path: '/characters',    title: '角色与场景',  sub: '角色参考图与场景设定库' },
  '/compare':       { key: 'cmp', path: '/compare',       title: '模型对比',    sub: '同一提示词多模型并发，AI 输出对比结论' },
  '/jobs':          { key: 'jb',  path: '/jobs',          title: '任务队列',    sub: '全部生成任务的进度、成片与报告' },
  '/models':        { key: 'mc',  path: '/models',        title: '模型配置',    sub: '接入各家视频 / 文本模型的密钥与参数' },
  '/settings':      { key: 'st',  path: '/settings',      title: '设置',        sub: '环境依赖与系统状态' },
}

function matchPage(pathname: string) {
  const hit = Object.keys(PAGES)
    .filter((p) => pathname.startsWith(p))
    .sort((a, b) => b.length - a.length)[0]
  return hit ? PAGES[hit] : PAGES['/projects']
}

/** 侧边栏分组：把同类能力收在一起，减少 10 个平铺项的视觉噪音 */
const MENU_GROUPS = [
  {
    label: '内容生产',
    items: [
      { key: 'm2a', icon: <FileImageOutlined />, label: '漫画转漫剧' },
      { key: 'sb',  icon: <PictureOutlined />,   label: '分镜工作台' },
    ],
  },
  {
    label: '素材拆解',
    items: [
      { key: 'ma', icon: <FileSearchOutlined />, label: '漫画拆解' },
      { key: 'na', icon: <ReadOutlined />,       label: '小说拆解' },
      { key: 'ch', icon: <TeamOutlined />,       label: '角色与场景' },
    ],
  },
  {
    label: '模型与任务',
    items: [
      { key: 'cmp', icon: <ExperimentOutlined />,   label: '模型对比' },
      { key: 'mc',  icon: <ApiOutlined />,          label: '模型配置' },
      { key: 'jb',  icon: <PlaySquareOutlined />,   label: '任务队列' },
    ],
  },
  {
    label: '系统',
    items: [{ key: 'st', icon: <SettingOutlined />, label: '设置' }],
  },
]

export default function App() {
  const nav = useNavigate()
  const loc = useLocation()

  // 独立分享报告页：完全脱离应用外壳（无侧边栏 / 顶栏），打开即读
  if (loc.pathname.startsWith('/report/')) {
    return (
      <Routes>
        <Route path="/report/:jobId" element={<ReportPage />} />
      </Routes>
    )
  }

  const page = matchPage(loc.pathname)
  const isProjectDetail = loc.pathname.startsWith('/projects/')

  return (
    <Layout className="app-layout" hasSider style={{ minHeight: '100vh' }}>
      <Sider width={236} className="app-sider" breakpoint="lg" collapsedWidth={64}>
        <div className="app-logo" onClick={() => nav('/projects')}>
          <span className="app-logo-mark">🎬</span>
          <span className="app-logo-text">
            AI 漫剧工作流
            <em>Manga-to-Anime Studio</em>
          </span>
        </div>
        <Menu
          mode="inline"
          theme="dark"
          className="app-menu"
          selectedKeys={[isProjectDetail ? 'pj' : page.key]}
          onClick={(e) => {
            const map: Record<string, string> = Object.fromEntries(
              Object.values(PAGES).map((p) => [p.key, p.path]),
            )
            map.pj = map.pj || '/projects'
            nav(map[e.key] || '/projects')
          }}
          items={[
            { key: 'pj', icon: <AppstoreOutlined />, label: '项目' },
            ...MENU_GROUPS.map((g) => ({
              type: 'group' as const,
              key: g.label,
              label: g.label,
              children: g.items,
            })),
          ]}
        />
        <div className="app-sider-foot">
          <Tooltip title="AI 漫剧工作流 v0.1.0">
            <GithubOutlined />
          </Tooltip>
          <Text type="secondary" className="app-sider-version">v0.1.0</Text>
        </div>
      </Sider>

      <Layout className="app-main">
        <Header className="app-header">
          <nav className="app-breadcrumb" aria-label="位置">
            <span>工作台</span>
            <i>/</i>
            <strong>{isProjectDetail ? '项目详情' : page.title}</strong>
          </nav>
          <div className="app-header-actions">
            <span className="app-status">
              <i className="app-status-dot" />
              Manga-to-Anime Studio
            </span>
          </div>
        </Header>
        <Content className="app-content">
          <div className="app-content-inner">
            <Routes>
              <Route path="/" element={<Navigate to="/projects" replace />} />
              <Route path="/projects" element={<ProjectsPage />} />
              <Route path="/projects/:id" element={<ProjectDetailPage />} />
              <Route path="/manga2anime" element={<Manga2AnimePage />} />
              <Route path="/manga-analyze" element={<MangaAnalyzePage />} />
              <Route path="/novel-analyze" element={<NovelAnalyzePage />} />
              <Route path="/storyboard" element={<StoryboardPage />} />
              <Route path="/storyboard/:episodeId" element={<StoryboardPage />} />
              <Route path="/characters" element={<CharactersPage />} />
              <Route path="/compare" element={<ComparePage />} />
              <Route path="/jobs" element={<JobsPage />} />
              <Route path="/models" element={<ModelConfigPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Routes>
          </div>
        </Content>
      </Layout>
    </Layout>
  )
}
