import React from 'react'
import { Layout as AntLayout, Menu, Button, Typography } from 'antd'
import { 
  DashboardOutlined, 
  TeamOutlined, 
  MedicineBoxOutlined,
  LogoutOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'

const { Header, Sider, Content } = AntLayout
const { Text } = Typography

interface LayoutProps {
  children: React.ReactNode
}

const Layout: React.FC<LayoutProps> = ({ children }) => {
  const navigate = useNavigate()
  const location = useLocation()
  const { user, logout } = useAuthStore()

  const menuItems = [
    {
      key: '/dashboard',
      icon: <DashboardOutlined />,
      label: 'Dashboard',
      roles: ['chief_doctor', 'cmt_head', 'system_admin'],
    },
    {
      key: '/registrar',
      icon: <TeamOutlined />,
      label: 'Регистратура',
      roles: ['registrar', 'system_admin'],
    },
    {
      key: '/doctor',
      icon: <MedicineBoxOutlined />,
      label: 'Рабочее место врача',
      roles: ['doctor', 'occupational_doctor', 'system_admin'],
    },
  ]

  const filteredMenuItems = menuItems.filter(item => 
    !item.roles || item.roles.includes(user?.role || '')
  )

  const handleMenuClick = (e: { key: string }) => {
    navigate(e.key)
  }

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <AntLayout style={{ minHeight: '100vh' }}>
      <Sider theme="light" width={250}>
        <div style={{ padding: '20px', textAlign: 'center', borderBottom: '1px solid #f0f0f0' }}>
          <Text strong style={{ fontSize: '18px' }}>МилаТех МИС</Text>
        </div>
        <Menu
          mode="inline"
          selectedKeys={[location.pathname]}
          items={filteredMenuItems}
          onClick={handleMenuClick}
          style={{ borderRight: 0 }}
        />
      </Sider>
      <AntLayout>
        <Header style={{ background: '#fff', padding: '0 24px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <UserOutlined style={{ marginRight: 8 }} />
            <Text>{user?.display_name}</Text>
            <Text type="secondary" style={{ marginLeft: 8 }}>({user?.role})</Text>
          </div>
          <Button icon={<LogoutOutlined />} onClick={handleLogout}>
            Выйти
          </Button>
        </Header>
        <Content style={{ margin: '24px', padding: '24px', background: '#fff', borderRadius: '8px' }}>
          {children}
        </Content>
      </AntLayout>
    </AntLayout>
  )
}

export default Layout