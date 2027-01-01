import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Spin, Typography } from 'antd';
import { PictureOutlined } from '@ant-design/icons';
import { characterApi, projectApi, type CoverDraft, type CoverOptions } from '../services/api';
import type { Character, Project } from '../types';
import { PictureCastSelect } from './PictureCastSelect';

interface CoverModalProps {
  project: Project;
  /** The user has confirmed this prompt. */
  onConfirm: (cover: CoverOptions) => void;
  onClose: () => void;
}

export const CoverModal: React.FC<CoverModalProps> = ({ project, onConfirm, onClose }) => {
  const [characters, setCharacters] = useState<Character[]>([]);
  const [draft, setDraft] = useState<CoverDraft | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [prompt, setPrompt] = useState('');
  const [loading, setLoading] = useState(true);
  const latest = useRef(0);
  const close = useRef(onClose);
  close.current = onClose;

  const show = (result: CoverDraft) => {
    setDraft(result);
    setSelected(result.character_ids);
    setPrompt(result.prompt);
  };

  useEffect(() => {
    let current = true;
    Promise.all([characterApi.getCharacters(project.id), projectApi.draftCover(project.id, {})])
      .then(([cast, result]) => {
        if (!current) return;
        setCharacters(cast);
        show(result);
        setLoading(false);
      })
      .catch(() => { if (current) close.current(); }); // the request layer shows the reason
    return () => { current = false; };
  }, [project.id]);

  const choose = async (ids: string[]) => {
    if (!draft) return;
    const request = ++latest.current;
    setSelected(ids);
    setLoading(true);
    try {
      const edited = prompt !== draft.default_prompt ? { prompt, people: draft.people } : {};
      const result = await projectApi.draftCover(project.id, { character_ids: ids, ...edited });
      if (request === latest.current) show(result);
    } catch {
      if (request === latest.current) setSelected(draft.character_ids); // the prompt still names these
    } finally {
      if (request === latest.current) setLoading(false);
    }
  };

  const ownWording = !loading && !!draft?.people && !prompt.includes(draft.people);

  return (
    <Modal
      open
      centered
      width={760}
      title={`《${project.title}》的封面`}
      onCancel={onClose}
      styles={{ body: { maxHeight: 'calc(100vh - 200px)', overflowY: 'auto', overflowX: 'hidden', marginInline: -12, paddingInline: 12 } }}
      footer={[
        <Button key="cancel" onClick={onClose}>取消</Button>,
        <Button
          key="generate"
          type="primary"
          icon={<PictureOutlined />}
          disabled={loading || !prompt.trim()}
          onClick={() => onConfirm({ prompt, character_ids: selected })}
        >
          生成封面
        </Button>,
      ]}
    >
      <Spin spinning={loading}>
        <Form layout="vertical">
          <PictureCastSelect characters={characters} value={selected} onChange={ids => void choose(ids)} disabled={!draft} />
          <Form.Item
            label="封面提示词"
            style={{ marginBottom: 0 }}
            extra={
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8, marginTop: 8 }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {draft?.app_sets_title
                    ? '模型只依据这段提示词和所选图像绘制。书名由应用印在画面上方，不必写入提示词。'
                    : '模型只依据这段提示词和所选图像绘制，书名也由模型写在画面上。'}
                </Typography.Text>
                {draft && prompt !== draft.default_prompt && (
                  <Button type="link" size="small" disabled={loading} onClick={() => setPrompt(draft.default_prompt)}>
                    恢复默认提示词
                  </Button>
                )}
              </div>
            }
          >
            <Input.TextArea
              value={prompt}
              maxLength={8000}
              disabled={loading}
              autoSize={{ minRows: 9, maxRows: 16 }}
              onChange={event => setPrompt(event.target.value)}
            />
          </Form.Item>
          {ownWording && (
            <Alert
              type="info"
              showIcon
              style={{ marginTop: 12 }}
              message="您已修改提示词中介绍角色的部分，更换角色或组织时，这部分不会自动更新。"
            />
          )}
        </Form>
      </Spin>
    </Modal>
  );
};
