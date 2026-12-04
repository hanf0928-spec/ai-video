
import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ConfigProvider, theme } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import App from './App'
import './index.css'

/** 与 index.css 中的 CSS 变量保持一致的中性色阶，避免 antd 默认灰与自定义深色打架 */
const SURFACE = {
  bgBase: '#0b0d12',
  bgContainer: '#14171f',
  bgElevated: '#1a1e28',
  border: '#232936',
  borderSecondary: '#1c2230',
  text: '#e8eaf0',
  textSecondary: '#9aa3b5',
  textTertiary: '#6b7487',
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        algorithm: theme.darkAlgorithm,
        token: {
          colorPrimary: '#8b5cf6',
          colorInfo: '#8b5cf6',
          colorBgBase: SURFACE.bgBase,
          colorBgContainer: SURFACE.bgContainer,
          colorBgElevated: SURFACE.bgElevated,
          colorBorder: SURFACE.border,
          colorBorderSecondary: SURFACE.borderSecondary,
          colorText: SURFACE.text,
          colorTextSecondary: SURFACE.textSecondary,
          colorTextTertiary: SURFACE.textTertiary,
          borderRadius: 8,
          borderRadiusLG: 12,
          fontSize: 14,
          controlHeight: 34,
          wireframe: false,
        },
        components: {
          Layout: {
            headerBg: 'transparent',
            siderBg: 'transparent',
            bodyBg: SURFACE.bgBase,
          },
          Card: { headerFontSize: 14, headerHeight: 44, paddingLG: 18 },
          Menu: {
            darkItemBg: 'transparent',
            darkSubMenuItemBg: 'transparent',
            darkItemSelectedBg: 'rgba(139, 92, 246, 0.14)',
            itemMarginInline: 10,
            itemBorderRadius: 8,
          },
          Table: { headerBg: '#171b24', rowHoverBg: '#1c2230', borderColor: SURFACE.border },
          Tag: { defaultBg: '#1f2532' },
          Input: { activeBorderColor: '#8b5cf6', hoverBorderColor: '#4a3f7a' },
          Select: { optionSelectedBg: 'rgba(139, 92, 246, 0.18)' },
          Button: { primaryShadow: '0 4px 14px -6px rgba(139, 92, 246, 0.8)' },
          Modal: { contentBg: '#14171f', headerBg: '#14171f' },
          Descriptions: { labelBg: '#171b24' },
        },
      }}
    >
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ConfigProvider>
  </React.StrictMode>,
)
