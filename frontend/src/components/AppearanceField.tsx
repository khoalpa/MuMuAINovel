import { useEffect, useRef, useState } from 'react';
import { Button, Form, Input, Space, Typography, message } from 'antd';
import type { FormInstance } from 'antd';
import { ThunderboltOutlined, UndoOutlined } from '@ant-design/icons';
import { characterApi } from '../services/api';

interface AppearanceFieldProps {
  /** The form around the field. The AI gets what is filled in there, saved or not. */
  form: FormInstance;
  projectId: string;
  characterId?: string;
  organization?: boolean;
  careers?: { id: string; name: string }[];
}

/**
 * The description of how a character or an organization looks, with a button that lets the AI complete it.
 * Its dialog needs destroyOnHidden: removing the field stops the AI, so that a late answer does not reach the next form.
 */
export const AppearanceField: React.FC<AppearanceFieldProps> = ({ form, projectId, characterId, organization = false, careers = [] }) => {
  const [writing, setWriting] = useState(false);
  const [before, setBefore] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const write = async () => {
    const values = form.getFieldsValue();
    const controller = new AbortController();
    request.current = controller;
    setWriting(true);
    try {
      const { appearance } = await characterApi.writeAppearance({
        project_id: projectId,
        character_id: characterId,
        is_organization: organization,
        name: values.name,
        age: values.age,
        gender: values.gender,
        career: careers.find(career => career.id === values.main_career_id)?.name,
        personality: values.personality,
        background: values.background,
        organization_type: values.organization_type,
        organization_purpose: values.organization_purpose,
        location: values.location,
        color: values.color,
        appearance: values.appearance,
      }, controller.signal);
      form.setFieldValue('appearance', appearance);
      setBefore(values.appearance ?? '');
    } catch (error) {
      if (!controller.signal.aborted) message.error(`生成失败: ${error instanceof Error ? error.message : ''}`);
    } finally {
      setWriting(false);
    }
  };

  const restore = () => {
    form.setFieldValue('appearance', before);
    setBefore(null);
  };

  return (
    <>
      <Form.Item label={organization ? '外观描写' : '外貌描写'} name="appearance" style={{ marginBottom: 4 }}>
        <Input.TextArea
          disabled={writing}
          maxLength={4000}
          autoSize={{ minRows: 4, maxRows: 12 }}
          placeholder={organization
            ? '总部的建筑、内部空间、光线和主色、标志物、徽记、成员的着装...'
            : '身高体型、脸型和肤色、头发、眼睛、明显特征、常穿的衣着、仪态...'}
        />
      </Form.Item>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 8, marginBottom: 12 }}>
        <Typography.Text type="secondary" style={{ flex: '1 1 240px', fontSize: 12 }}>
          AI写章节时只读取开头约100字，请把不变的特征写在前面。
        </Typography.Text>
        <Space size={0}>
          {before !== null && !writing && (
            <Button type="link" size="small" icon={<UndoOutlined />} onClick={restore}>恢复原文</Button>
          )}
          {writing && <Button type="link" size="small" onClick={() => request.current?.abort()}>取消</Button>}
          <Button type="link" size="small" icon={<ThunderboltOutlined />} loading={writing} onClick={() => void write()}>
            {writing ? '正在撰写...' : 'AI详细描写'}
          </Button>
        </Space>
      </div>
    </>
  );
};
