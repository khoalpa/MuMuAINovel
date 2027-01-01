import { useState } from 'react';
import { Alert, Button, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Table, Tag, Typography, message } from 'antd';
import { EditOutlined, PlusOutlined, UserAddOutlined } from '@ant-design/icons';
import { t } from '../i18n/runtime';
import { addressTermsApi, type AddressTable, type AddressTerms } from '../services/api';

interface AddressTermsTableProps {
  projectId: string;
  table: AddressTable;
  characters: { id: string; name: string; is_organization: boolean }[];
  isMobile: boolean;
  onChange: (table: AddressTable) => void;
  /** A character and a relation were created. */
  onCharacterCreated: () => void;
}

/** How the characters of a Vietnamese story address each other, one row for each direction. */
export const AddressTermsTable: React.FC<AddressTermsTableProps> = ({
  projectId, table, characters, isMobile, onChange, onCharacterCreated,
}) => {
  const [form] = Form.useForm();
  const [editing, setEditing] = useState<'new' | AddressTerms | null>(null);
  const [saving, setSaving] = useState(false);
  const people = characters.filter(character => !character.is_organization).map(({ id, name }) => ({ value: id, label: name }));

  const open = (row: 'new' | AddressTerms) => {
    form.resetFields();
    if (row !== 'new') form.setFieldsValue(row);
    setEditing(row);
  };

  /** Returns whether the change was saved. */
  const change = async (request: Promise<AddressTable>, failure: string) => {
    setSaving(true);
    try {
      onChange(await request);
      return true;
    } catch {
      message.error(failure);
      return false;
    } finally {
      setSaving(false);
    }
  };

  const save = async () => {
    const values = await form.validateFields();
    if (await change(addressTermsApi.save(projectId, values), t('保存称呼失败'))) setEditing(null);
  };

  const columns = [
    { title: '说话人', dataIndex: 'speaker', key: 'speaker', width: 130, render: (name: string) => <strong>{name}</strong> },
    { title: '听话人', dataIndex: 'listener', key: 'listener', width: 130 },
    { title: '自称', dataIndex: 'own', key: 'own', width: 130 },
    { title: '称呼对方', dataIndex: 'call', key: 'call', width: 160 },
    {
      title: '来源',
      key: 'source',
      width: 170,
      render: (_: unknown, row: AddressTerms) => (
        <Space size={4} wrap>
          {row.id ? <Tag color="blue">手动设定</Tag> : row.sure ? <Tag color="green">由关系推断</Tag>
            : <Tag color="orange" title="不确定的称呼只会标记，不会自动修正">按年龄推测</Tag>}
          {row.from_chapter > 1 && <Tag>{`从第${row.from_chapter}章开始`}</Tag>}
        </Space>
      ),
    },
    {
      title: '操作',
      key: 'action',
      width: 150,
      fixed: isMobile ? ('right' as const) : undefined,
      render: (_: unknown, row: AddressTerms) => (
        <Space size="small">
          <Button type="link" size="small" icon={<EditOutlined />} onClick={() => open(row)}>编辑</Button>
          {row.id && (
            <Popconfirm
              title="删除这条设定？"
              description="之后将重新使用自动推断的称呼。"
              onConfirm={() => change(addressTermsApi.remove(row.id!), t('删除称呼失败'))}
            >
              <Button type="link" danger size="small">删除</Button>
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ];

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 8 }}>
        <Typography.Text type="secondary" style={{ flex: '1 1 320px' }}>
          AI写章节时按此表使用称呼，写完后对白会与此表核对。称呼由关系、年龄和性别推断，可以修改。
        </Typography.Text>
        <Button icon={<PlusOutlined />} onClick={() => open('new')} disabled={people.length < 2}>添加称呼</Button>
      </div>

      {table.relatives.map(relative => (
        <Alert
          key={relative.owner_id + relative.kin}
          type="info"
          showIcon
          message={`故事中出现了“${relative.name}”，但还没有角色档案。`}
          description="创建档案后，AI会知道这位亲属是谁，以后的章节也会保持一致。"
          action={
            <Button
              size="small"
              icon={<UserAddOutlined />}
              loading={saving}
              onClick={async () => {
                if (await change(addressTermsApi.createRelative(projectId, relative.owner_id, relative.kin), t('创建档案失败'))) {
                  message.success('档案已创建，可在角色管理中补充详情');
                  onCharacterCreated();
                }
              }}
            >
              创建档案
            </Button>
          }
        />
      ))}

      <Table
        columns={columns}
        dataSource={table.terms}
        rowKey={row => row.id ?? `${row.speaker_id}-${row.listener_id}`}
        pagination={false}
        size={isMobile ? 'small' : 'middle'}
        scroll={{ x: 800, y: isMobile ? 'calc(100vh - 420px)' : 'calc(100vh - 480px)' }}
        locale={{ emptyText: '还没有可推断的称呼。请先添加角色关系，并填写年龄和性别。' }}
      />

      <Modal
        title={editing === 'new' ? '添加称呼' : '编辑称呼'}
        open={editing !== null}
        onCancel={() => setEditing(null)}
        onOk={() => void save()}
        confirmLoading={saving}
        okText="保存"
        cancelText="取消"
        centered
        forceRender
      >
        <Form form={form} layout="vertical" initialValues={{ from_chapter: 1 }}>
          <Form.Item name="speaker_id" label="说话人" rules={[{ required: true, message: '请选择角色' }]}>
            <Select options={people} showSearch optionFilterProp="label" disabled={editing !== 'new'} />
          </Form.Item>
          <Form.Item
            name="listener_id"
            label="听话人"
            dependencies={['speaker_id']}
            rules={[
              { required: true, message: '请选择角色' },
              ({ getFieldValue }) => ({
                validator: (_, value) => value && value === getFieldValue('speaker_id')
                  ? Promise.reject(new Error('请选择两个不同的角色')) : Promise.resolve(),
              }),
            ]}
          >
            <Select options={people} showSearch optionFilterProp="label" disabled={editing !== 'new'} />
          </Form.Item>
          <Form.Item
            name="own"
            label="自称"
            extra="可以填写多个，用逗号分隔，最常用的放在最前面。"
            rules={[{ required: true, whitespace: true, message: '请填写自称' }]}
          >
            <Input maxLength={100} placeholder="mẹ" />
          </Form.Item>
          <Form.Item name="call" label="称呼对方" rules={[{ required: true, whitespace: true, message: '请填写对对方的称呼' }]}>
            <Input maxLength={100} placeholder="con" />
          </Form.Item>
          <Form.Item
            name="from_chapter"
            label="从第几章开始使用"
            extra="关系变化时，可以为后面的章节另外设定称呼。"
            rules={[{ required: true, message: '请填写章节序号' }]}
          >
            <InputNumber min={1} precision={0} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
};
