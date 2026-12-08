import React, { useEffect, useState } from 'react'
import { Card, Row, Col, Statistic, Typography, Spin, message } from 'antd'
import { 
  TeamOutlined, 
  CheckCircleOutlined, 
  ClockCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import apiClient from '../api/client'

const { Title } = Typography

interface DashboardData {
  date: string
  pmo: {
    total: number
    completed: number
    in_progress: number
    problems: number
  }
  queue: {
    total: number
    completed: number
    waiting: number
  }
  avg_wait_minutes: number
  avg_pmo_minutes: number
  max_queue: {
    service_point_id: number | null
    waiting_count: number
  }
}

const Dashboard: React.FC = () => {
  const [data, setData] = useState<DashboardData | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    loadDashboard()
  }, [])

  const loadDashboard = async () => {
    try {
      const response = await apiClient.get<DashboardData>('/bi/dashboard/executive')
      setData(response.data)
    } catch (error) {
      message.error('Ошибка загрузки данных')
    } finally {
      setLoading(false)
    }
  }

  if (loading) {
    return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />
  }

  if (!data) {
    return <div>Нет данных</div>
  }

  return (
    <div>
      <Title level={2}>Dashboard руководителя</Title>
      <Text type="secondary">Данные за {data.date}</Text>

      <Row gutter={[16, 16]} style={{ marginTop: 24 }}>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Всего ПМО сегодня"
              value={data.pmo.total}
              prefix={<TeamOutlined />}
              valueStyle={{ color: '#1890ff' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Завершено"
              value={data.pmo.completed}
              prefix={<CheckCircleOutlined />}
              valueStyle={{ color: '#52c41a' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="В процессе"
              value={data.pmo.in_progress}
              prefix={<ClockCircleOutlined />}
              valueStyle={{ color: '#faad14' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Проблемные"
              value={data.pmo.problems}
              prefix={<WarningOutlined />}
              valueStyle={{ color: '#ff4d4f' }}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 24 }}>
        <Col xs={24} sm={12}>
          <Card title="Электронная очередь">
            <Row gutter={16}>
              <Col span={12}>
                <Statistic title="Всего талонов" value={data.queue.total} />
              </Col>
              <Col span={12}>
                <Statistic title="Завершено" value={data.queue.completed} valueStyle={{ color: '#52c41a' }} />
              </Col>
              <Col span={12}>
                <Statistic title="Ожидают" value={data.queue.waiting} valueStyle={{ color: '#faad14' }} />
              </Col>
              <Col span={12}>
                <Statistic 
                  title="Среднее ожидание" 
                  value={data.avg_wait_minutes} 
                  suffix="мин"
                />
              </Col>
            </Row>
          </Card>
        </Col>

        <Col xs={24} sm={12}>
          <Card title="Производительность">
            <Row gutter={16}>
              <Col span={12}>
                <Statistic 
                  title="Среднее время ПМО" 
                  value={data.avg_pmo_minutes} 
                  suffix="мин"
                />
              </Col>
              <Col span={12}>
                <Statistic 
                  title="Макс. очередь" 
                  value={data.max_queue.waiting_count}
                  suffix="чел."
                  valueStyle={{ color: data.max_queue.waiting_count > 10 ? '#ff4d4f' : '#52c41a' }}
                />
              </Col>
            </Row>
          </Card>
        </Col>
      </Row>
    </div>
  )
}

export default Dashboard