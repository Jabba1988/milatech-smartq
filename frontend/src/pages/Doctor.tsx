import React, { useEffect, useState } from 'react'
import { Card, List, Typography, Button, Modal, Form, Input, InputNumber, Select, message, Tabs, Descriptions, Tag } from 'antd'
import { UserOutlined, FileTextOutlined } from '@ant-design/icons'
import { doctorApi, QueueItem, FormField } from '../api/doctor'
import { useAuthStore } from '../store/authStore'

const { Title, Text } = Typography
const { TextArea } = Input

const Doctor: React.FC = () => {
  const { user } = useAuthStore()
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedPatient, setSelectedPatient] = useState<QueueItem | null>(null)
  const [patientCard, setPatientCard] = useState<any>(null)
  const [formTemplate, setFormTemplate] = useState<{ id: number; name: string; fields_schema: FormField[] } | null>(null)
  const [examinationModalVisible, setExaminationModalVisible] = useState(false)
  const [form] = Form.useForm()

  useEffect(() => {
    loadQueue()
  }, [])

  const loadQueue = async () => {
    setLoading(true)
    try {
      const data = await doctorApi.getMyQueue()
      setQueue(data)
    } catch (error) {
      message.error('Ошибка загрузки очереди')
    } finally {
      setLoading(false)
    }
  }

  const handleSelectPatient = async (item: QueueItem) => {
    setSelectedPatient(item)
    
    try {
      const [card, template] = await Promise.all([
        doctorApi.getPatientFullCard(item.patient_id),
        doctorApi.getFormTemplate(user?.role || ''),
      ])
      setPatientCard(card)
      setFormTemplate(template)
      setExaminationModalVisible(true)
    } catch (error) {
      message.error('Ошибка загрузки данных пациента')
    }
  }

  const handleSaveExamination = async (values: any) => {
    if (!selectedPatient) return

    try {
      await doctorApi.saveExamination(
        selectedPatient.patient_id,
        user?.role || '',
        values,
        selectedPatient.step_id
      )
      message.success('Осмотр сохранён')
      setExaminationModalVisible(false)
      form.resetFields()
      loadQueue()
    } catch (error) {
      message.error('Ошибка сохранения осмотра')
    }
  }

  const renderFormField = (field: FormField) => {
    switch (field.type) {
      case 'textarea':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <TextArea rows={4} placeholder={field.placeholder} />
          </Form.Item>
        )
      
      case 'number':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={`${field.label}${field.unit ? `, ${field.unit}` : ''}`}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <InputNumber style={{ width: '100%' }} placeholder={field.placeholder} />
          </Form.Item>
        )
      
      case 'select':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Выберите ${field.label}` }] : []}
          >
            <Select placeholder={field.placeholder}>
              {field.options?.map((opt) => (
                <Select.Option key={opt} value={opt}>{opt}</Select.Option>
              ))}
            </Select>
          </Form.Item>
        )
      
      case 'group':
        return (
          <Card key={field.id} title={field.label} size="small" style={{ marginBottom: 16 }}>
            {field.fields?.map((subField) => renderFormField(subField))}
          </Card>
        )
      
      default:
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <Input placeholder={field.placeholder} />
          </Form.Item>
        )
    }
  }

  return (
    <div>
      <Title level={2}>Рабочее место врача</Title>

      <Card title="Очередь пациентов" loading={loading}>
        <List
          dataSource={queue}
          renderItem={(item) => (
            <List.Item
              actions={[
                <Button 
                  type="primary" 
                  icon={<FileTextOutlined />}
                  onClick={() => handleSelectPatient(item)}
                >
                  Начать приём
                </Button>,
              ]}
            >
              <List.Item.Meta
                avatar={<UserOutlined style={{ fontSize: 24 }} />}
                title={item.patient_name}
                description={
                  <Space direction="vertical" size={0}>
                    <Text>{item.enterprise_name}</Text>
                    <Text type="secondary">{item.position}</Text>
                    {item.cabinet && <Text type="secondary">Кабинет: {item.cabinet}</Text>}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
      </Card>

      <Modal
        title={`Осмотр: ${selectedPatient?.patient_name}`}
        open={examinationModalVisible}
        onCancel={() => setExaminationModalVisible(false)}
        footer={null}
        width={1000}
      >
        <Tabs
          items={[
            {
              key: 'form',
              label: 'Осмотр',
              children: formTemplate && (
                <Form
                  form={form}
                  layout="vertical"
                  onFinish={handleSaveExamination}
                >
                  {formTemplate.fields_schema.map((field) => renderFormField(field))}
                  
                  <Form.Item>
                    <Button type="primary" htmlType="submit" block>
                      Сохранить осмотр
                    </Button>
                  </Form.Item>
                </Form>
              ),
            },
            {
              key: 'history',
              label: 'История',
              children: patientCard && (
                <div>
                  <Title level={4}>Жизненные показатели (динамика)</Title>
                  {patientCard.history.dynamics && (
                    <Descriptions bordered column={2} size="small">
                      {patientCard.history.dynamics.systolic_bp && (
                        <Descriptions.Item label="АД систолическое">
                          {patientCard.history.dynamics.systolic_bp.join(' → ')} мм рт.ст.
                        </Descriptions.Item>
                      )}
                      {patientCard.history.dynamics.weight_kg && (
                        <Descriptions.Item label="Масса тела">
                          {patientCard.history.dynamics.weight_kg.join(' → ')} кг
                        </Descriptions.Item>
                      )}
                    </Descriptions>
                  )}

                  <Title level={4} style={{ marginTop: 24 }}>Лабораторные результаты</Title>
                  {patientCard.lab_results.map((order: any) => (
                    <Card key={order.order_id} size="small" title={order.research_code} style={{ marginBottom: 8 }}>
                      {order.results.map((result: any) => (
                        <div key={result.indicator_name} style={{ marginBottom: 8 }}>
                          <Text>{result.indicator_name}: </Text>
                          <Text strong>{result.value_numeric || result.value_text} {result.unit}</Text>
                          {result.is_pathological && (
                            <Tag color="red" style={{ marginLeft: 8 }}>Патология</Tag>
                          )}
                          {result.ref_min && result.ref_max && (
                            <Text type="secondary" style={{ marginLeft: 8 }}>
                              (норма: {result.ref_min} - {result.ref_max})
                            </Text>
                          )}
                        </div>
                      ))}
                    </Card>
                  ))}
                </div>
              ),
            },
          ]}
        />
      </Modal>
    </div>
  )
}

export default Doctor