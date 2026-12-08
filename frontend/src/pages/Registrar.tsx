import React, { useEffect, useState } from 'react'
import { Table, Card, Tag, Typography, Button, Space, Modal, Steps, message, Select } from 'antd'
import { EyeOutlined, PlayCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { registrarApi, TodayCase, RouteStep } from '../api/registrar'

const { Title, Text } = Typography

const Registrar: React.FC = () => {
  const [cases, setCases] = useState<TodayCase[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedCase, setSelectedCase] = useState<TodayCase | null>(null)
  const [routeModalVisible, setRouteModalVisible] = useState(false)
  const [routeSteps, setRouteSteps] = useState<RouteStep[]>([])
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined)

  useEffect(() => {
    loadCases()
  }, [statusFilter])

  const loadCases = async () => {
    setLoading(true)
    try {
      const data = await registrarApi.getTodayCases(statusFilter)
      setCases(data)
    } catch (error) {
      message.error('Ошибка загрузки данных')
    } finally {
      setLoading(false)
    }
  }

  const handleViewRoute = async (caseId: number) => {
    try {
      const data = await registrarApi.getCaseRoute(caseId)
      setRouteSteps(data.steps)
      setRouteModalVisible(true)
    } catch (error) {
      message.error('Ошибка загрузки маршрута')
    }
  }

  const handleStartCase = async (caseId: number) => {
    try {
      await registrarApi.startCase(caseId)
      message.success('ПМО начато')
      loadCases()
    } catch (error: any) {
      message.error(error.response?.data?.detail || 'Ошибка')
    }
  }

  const columns = [
    {
      title: 'Статус',
      dataIndex: 'status_color',
      key: 'status_color',
      width: 80,
      render: (color: string, record: TodayCase) => (
        <Tag color={color === '🟢' ? 'green' : color === '🟡' ? 'orange' : color === '🔴' ? 'red' : 'default'}>
          {record.status_text}
        </Tag>
      ),
    },
    {
      title: 'Пациент',
      dataIndex: 'patient_name',
      key: 'patient_name',
    },
    {
      title: 'Предприятие',
      dataIndex: 'enterprise_name',
      key: 'enterprise_name',
    },
    {
      title: 'Должность',
      dataIndex: 'position',
      key: 'position',
    },
    {
      title: 'Прогресс',
      key: 'progress',
      render: (_: any, record: TodayCase) => (
        <Text>
          {record.progress.completed_steps} / {record.progress.total_steps}
        </Text>
      ),
    },
    {
      title: 'Ожидание',
      key: 'estimated_time',
      render: (_: any, record: TodayCase) => (
        <Text type={record.progress.estimated_completion_minutes > 60 ? 'danger' : undefined}>
          {record.progress.estimated_completion_minutes} мин
        </Text>
      ),
    },
    {
      title: 'Действия',
      key: 'actions',
      render: (_: any, record: TodayCase) => (
        <Space>
          <Button 
            icon={<EyeOutlined />} 
            size="small"
            onClick={() => handleViewRoute(record.id)}
          >
            Маршрут
          </Button>
          {record.status === 'planned' && (
            <Button 
              type="primary"
              icon={<PlayCircleOutlined />} 
              size="small"
              onClick={() => handleStartCase(record.id)}
            >
              Начать
            </Button>
          )}
        </Space>
      ),
    },
  ]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }}>
        <Title level={2}>Рабочее место регистратора</Title>
        <Space>
          <Select
            placeholder="Фильтр по статусу"
            allowClear
            style={{ width: 200 }}
            onChange={(value) => setStatusFilter(value)}
            options={[
              { value: 'planned', label: 'Запланированные' },
              { value: 'in_progress', label: 'В процессе' },
              { value: 'completed', label: 'Завершённые' },
            ]}
          />
          <Button icon={<ReloadOutlined />} onClick={loadCases}>
            Обновить
          </Button>
        </Space>
      </div>

      <Card>
        <Table
          dataSource={cases}
          columns={columns}
          rowKey="id"
          loading={loading}
          pagination={{ pageSize: 20 }}
          rowClassName={(record) => {
            if (record.status_color === '🔴') return 'row-danger'
            if (record.status_color === '🟡') return 'row-warning'
            return ''
          }}
        />
      </Card>

      <Modal
        title={`Маршрут пациента`}
        open={routeModalVisible}
        onCancel={() => setRouteModalVisible(false)}
        footer={null}
        width={800}
      >
        <Steps
          direction="vertical"
          current={routeSteps.filter(s => s.status === 'completed').length}
          items={routeSteps.map((step) => ({
            title: `${step.step_order}. ${step.specialist_role}`,
            description: (
              <Space direction="vertical" size={0}>
                <Text type="secondary">
                  Кабинет: {step.cabinet || 'Не указан'}
                </Text>
                <Tag color={
                  step.status === 'completed' ? 'green' :
                  step.status === 'in_progress' ? 'blue' :
                  'default'
                }>
                  {step.status === 'completed' ? 'Пройден' :
                   step.status === 'in_progress' ? 'В процессе' :
                   'Ожидает'}
                </Tag>
              </Space>
            ),
            status: step.status === 'completed' ? 'finish' :
                    step.status === 'in_progress' ? 'process' : 'wait',
          }))}
        />
      </Modal>

      <style>{`
        .row-danger {
          background-color: #fff2f0;
        }
        .row-warning {
          background-color: #fffbe6;
        }
      `}</style>
    </div>
  )
}

export default Registrar