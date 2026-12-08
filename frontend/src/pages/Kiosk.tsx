import React, { useState } from 'react'
import { Card, Typography, Input, Button, Result, Space, message } from 'antd'
import { UserOutlined, PhoneOutlined, CheckCircleOutlined } from '@ant-design/icons'
import apiClient from '../api/client'

const { Title, Text } = Typography

const Kiosk: React.FC = () => {
  const [step, setStep] = useState<'input' | 'result'>('input')
  const [snils, setSnils] = useState('')
  const [phone, setPhone] = useState('')
  const [ticketInfo, setTicketInfo] = useState<any>(null)
  const [loading, setLoading] = useState(false)

  const handleGetTicket = async () => {
    if (!snils && !phone) {
      message.error('Введите СНИЛС или телефон')
      return
    }

    setLoading(true)
    try {
      const KIOSK_API_KEY = 'demo-kiosk-key' // В реальности берётся из env
      const response = await apiClient.post('/kiosk/tickets', null, {
        params: {
          snils: snils || undefined,
          phone: phone || undefined,
        },
        headers: {
          'X-Kiosk-API-Key': KIOSK_API_KEY,
        },
      })
      setTicketInfo(response.data)
      setStep('result')
    } catch (error: any) {
      message.error(error.response?.data?.detail || 'Ошибка получения талона')
    } finally {
      setLoading(false)
    }
  }

  const handleReset = () => {
    setStep('input')
    setSnils('')
    setPhone('')
    setTicketInfo(null)
  }

  return (
    <div style={{ 
      minHeight: '100vh', 
      background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'center',
      padding: 40,
    }}>
      <Card style={{ width: 600, borderRadius: 16 }} bodyStyle={{ padding: 48 }}>
        {step === 'input' ? (
          <>
            <div style={{ textAlign: 'center', marginBottom: 40 }}>
              <Title level={1}>Добро пожаловать!</Title>
              <Text style={{ fontSize: 18 }}>
                Пожалуйста, введите СНИЛС или номер телефона
              </Text>
            </div>

            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <Input
                size="large"
                prefix={<UserOutlined />}
                placeholder="СНИЛС (123-456-789 00)"
                value={snils}
                onChange={(e) => setSnils(e.target.value)}
              />
              
              <Input
                size="large"
                prefix={<PhoneOutlined />}
                placeholder="+7 (999) 123-45-67"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />

              <Button
                type="primary"
                size="large"
                block
                onClick={handleGetTicket}
                loading={loading}
                style={{ height: 60, fontSize: 18 }}
              >
                Получить талон
              </Button>
            </Space>
          </>
        ) : (
          <Result
            icon={<CheckCircleOutlined style={{ color: '#52c41a' }} />}
            title={<Text style={{ fontSize: 48 }}>{ticketInfo?.ticket_number}</Text>}
            subTitle={
              <Space direction="vertical" size="middle" style={{ marginTop: 24 }}>
                <Text style={{ fontSize: 24 }}>
                  Кабинет: {ticketInfo?.cabinet}
                </Text>
                <Text style={{ fontSize: 20 }}>
                  Этаж: {ticketInfo?.floor}
                </Text>
                <Text style={{ fontSize: 20 }}>
                  Позиция в очереди: {ticketInfo?.position_in_queue}
                </Text>
                <Text style={{ fontSize: 18 }} type="secondary">
                  Ожидаемое время: ~{ticketInfo?.estimated_wait_minutes} мин
                </Text>
              </Space>
            }
            extra={
              <Button size="large" onClick={handleReset}>
                Новый талон
              </Button>
            }
          />
        )}
      </Card>
    </div>
  )
}

export default Kiosk