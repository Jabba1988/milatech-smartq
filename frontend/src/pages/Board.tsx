import React, { useEffect, useState } from 'react'
import { Typography, Card, List, Tag } from 'antd'
import { useWebSocket } from '../hooks/useWebSocket'
import apiClient from '../api/client'

const { Title, Text } = Typography

interface QueueState {
  waiting_count: number
  called_count: number
  waiting_tickets: Array<{ number: string; priority: string }>
  called_tickets: Array<{ number: string; cabinet: string | null }>
  avg_wait_minutes: number
}

const Board: React.FC = () => {
  const [queueState, setQueueState] = useState<QueueState | null>(null)
  const [currentCall, setCurrentCall] = useState<{ ticket_number: string; cabinet: string | null; voice_message: string } | null>(null)
  const { lastMessage, isConnected } = useWebSocket('ws://localhost:8000/ws/board')

  useEffect(() => {
    loadInitialState()
  }, [])

  useEffect(() => {
    if (lastMessage) {
      if (lastMessage.type === 'initial_state' || lastMessage.type === 'queue_update') {
        setQueueState(lastMessage.data)
      } else if (lastMessage.type === 'ticket_called') {
        setCurrentCall(lastMessage.data)
        setQueueState(lastMessage.queue_state)
        
        // Голосовое оповещение
        speak(lastMessage.data.voice_message)
        
        // Скрываем вызов через 10 секунд
        setTimeout(() => setCurrentCall(null), 10000)
      }
    }
  }, [lastMessage])

  const loadInitialState = async () => {
    try {
      const response = await apiClient.get<QueueState>('/board/state')
      setQueueState(response.data)
    } catch (error) {
      console.error('Ошибка загрузки состояния очереди')
    }
  }

  const speak = (text: string) => {
    if ('speechSynthesis' in window) {
      const utterance = new SpeechSynthesisUtterance(text)
      utterance.lang = 'ru-RU'
      utterance.rate = 0.9
      window.speechSynthesis.speak(utterance)
    }
  }

  return (
    <div style={{ 
      minHeight: '100vh', 
      background: '#001529', 
      padding: '40px',
      color: '#fff',
    }}>
      <div style={{ textAlign: 'center', marginBottom: 40 }}>
        <Title level={1} style={{ color: '#fff', marginBottom: 8 }}>
          МилаТех МИС
        </Title>
        <Text style={{ color: '#1890ff', fontSize: 18 }}>
          Электронная очередь
        </Text>
        {!isConnected && (
          <Tag color="red" style={{ marginLeft: 16 }}>Нет соединения</Tag>
        )}
      </div>

      {currentCall && (
        <Card 
          style={{ 
            marginBottom: 40, 
            background: '#52c41a',
            border: 'none',
          }}
          bodyStyle={{ padding: 40, textAlign: 'center' }}
        >
          <Title style={{ color: '#fff', fontSize: 72, margin: 0 }}>
            {currentCall.ticket_number}
          </Title>
          <Text style={{ color: '#fff', fontSize: 36 }}>
            Кабинет {currentCall.cabinet}
          </Text>
        </Card>
      )}

      <div style={{ display: 'flex', gap: 24 }}>
        <Card 
          title={<Text style={{ color: '#fff', fontSize: 24 }}>Ожидают</Text>}
          style={{ flex: 1, background: '#002140', border: 'none' }}
          headStyle={{ borderBottom: '1px solid #1890ff' }}
          bodyStyle={{ padding: 24 }}
        >
          <List
            dataSource={queueState?.waiting_tickets || []}
            renderItem={(ticket) => (
              <List.Item style={{ border: 'none', padding: '12px 0' }}>
                <Text style={{ color: '#fff', fontSize: 32 }}>
                  {ticket.number}
                </Text>
                {ticket.priority === 'high' && (
                  <Tag color="orange" style={{ marginLeft: 16 }}>Приоритет</Tag>
                )}
              </List.Item>
            )}
          />
          <Text style={{ color: '#1890ff', fontSize: 18 }}>
            Всего: {queueState?.waiting_count || 0}
          </Text>
        </Card>

        <Card 
          title={<Text style={{ color: '#fff', fontSize: 24 }}>Вызваны</Text>}
          style={{ flex: 1, background: '#002140', border: 'none' }}
          headStyle={{ borderBottom: '1px solid #52c41a' }}
          bodyStyle={{ padding: 24 }}
        >
          <List
            dataSource={queueState?.called_tickets || []}
            renderItem={(ticket) => (
              <List.Item style={{ border: 'none', padding: '12px 0' }}>
                <Text style={{ color: '#52c41a', fontSize: 32 }}>
                  {ticket.number}
                </Text>
                <Text style={{ color: '#fff', fontSize: 24, marginLeft: 16 }}>
                  → Каб. {ticket.cabinet}
                </Text>
              </List.Item>
            )}
          />
          <Text style={{ color: '#52c41a', fontSize: 18 }}>
            Среднее ожидание: {queueState?.avg_wait_minutes || 0} мин
          </Text>
        </Card>
      </div>
    </div>
  )
}

export default Board