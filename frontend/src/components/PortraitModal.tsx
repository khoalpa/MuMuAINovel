import { useEffect, useState } from 'react';
import { Alert, Button, Image, Input, Modal, Popconfirm, Space, Spin, Typography, Upload, message, theme } from 'antd';
import { BankOutlined, DeleteOutlined, DownloadOutlined, PictureOutlined, UploadOutlined, UserOutlined } from '@ant-design/icons';
import { displayText } from '../i18n/runtime';
import { characterApi } from '../services/api';
import type { Character } from '../types';
import { missingDetails } from '../utils/portrait';

interface PortraitModalProps {
  character: Character | null;
  drawing: boolean;
  /** Resolves once the task is queued; the page follows the task itself. */
  onDraw: (character: Character, prompt: string) => Promise<void>;
  /** A picture was uploaded or deleted. */
  onChanged: () => void;
  onClose: () => void;
}

export const PortraitModal: React.FC<PortraitModalProps> = ({ character, drawing, onDraw, onChanged, onClose }) => {
  const { token } = theme.useToken();
  const [prompt, setPrompt] = useState('');
  const [defaultPrompt, setDefaultPrompt] = useState('');
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const id = character?.id;

  useEffect(() => {
    if (!id) return;
    let current = true;
    setPrompt('');
    setDefaultPrompt('');
    setLoading(true);
    characterApi.getPortraitPrompt(id)
      .then(result => {
        if (!current) return;
        setPrompt(result.prompt);
        setDefaultPrompt(result.default_prompt);
      })
      .catch(() => undefined) // the request layer shows the reason
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [id]);

  if (!character) return null;

  const missing = missingDetails(character).map(displayText).join(', ').toLowerCase();

  const draw = async () => {
    setSending(true);
    try {
      await onDraw(character, prompt);
    } finally {
      setSending(false);
    }
  };

  const upload = async (file: File) => {
    setUploading(true);
    try {
      await characterApi.uploadPortrait(character.id, file);
      message.success('图像已上传');
      onChanged();
    } catch {
      message.error('上传失败');
    } finally {
      setUploading(false);
    }
  };

  const remove = async () => {
    try {
      await characterApi.deletePortrait(character.id);
      message.success('图像已删除');
      setPrompt(defaultPrompt);
      onChanged();
    } catch {
      message.error('删除失败');
    }
  };

  return (
    <Modal
      open
      centered
      width={760}
      title={`${character.name}的图像`}
      onCancel={onClose}
      footer={
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
          <Space wrap>
            <Upload
              accept="image/png,image/jpeg,image/webp"
              showUploadList={false}
              disabled={drawing || uploading}
              beforeUpload={file => { void upload(file); return false; }}
            >
              <Button icon={<UploadOutlined />} loading={uploading} disabled={drawing}>上传图像</Button>
            </Upload>
            {character.avatar_url && (
              <>
                {/* An imported file can name any address: only link to pictures kept by the app. */}
                {character.avatar_url.startsWith('/api/') && (
                  <Button icon={<DownloadOutlined />} href={character.avatar_url} download={`${character.name}.jpg`}>
                    下载
                  </Button>
                )}
                <Popconfirm title="确定删除这张图像吗？" okText="删除" cancelText="取消" onConfirm={remove}>
                  <Button danger icon={<DeleteOutlined />} disabled={drawing}>删除</Button>
                </Popconfirm>
              </>
            )}
          </Space>
          <Button
            type="primary"
            icon={<PictureOutlined />}
            style={{ marginLeft: 'auto' }}
            loading={drawing || sending}
            disabled={loading || uploading || !prompt.trim()}
            onClick={() => void draw()}
          >
            {drawing ? '正在绘制...' : character.avatar_url ? '重新绘制' : '绘制图像'}
          </Button>
        </div>
      }
    >
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
        <div style={{ flex: '1 1 260px', maxWidth: 320, margin: '0 auto' }}>
          <Spin spinning={drawing}>
            {character.avatar_url ? (
              <Image
                src={character.avatar_url}
                alt={character.name}
                width="100%"
                style={{ aspectRatio: '1', objectFit: 'cover', borderRadius: token.borderRadiusLG }}
              />
            ) : (
              <div
                style={{
                  aspectRatio: '1',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 64,
                  color: token.colorTextQuaternary,
                  background: token.colorFillQuaternary,
                  borderRadius: token.borderRadiusLG,
                }}
              >
                {character.is_organization ? <BankOutlined /> : <UserOutlined />}
              </div>
            )}
          </Spin>
        </div>
        <div style={{ flex: '2 1 320px' }}>
          {missing && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 12 }}
              message={`尚未填写：${missing}。模型会自行猜测，可直接补充到下方描述中。`}
            />
          )}
          <Input.TextArea
            value={prompt}
            maxLength={4000}
            disabled={loading}
            autoSize={{ minRows: 9, maxRows: 16 }}
            onChange={event => setPrompt(event.target.value)}
          />
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginTop: 8 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              模型只依据这段描述绘制。第一段决定画风，其余取自角色资料。
            </Typography.Text>
            {prompt !== defaultPrompt && (
              <Button type="link" size="small" onClick={() => setPrompt(defaultPrompt)}>恢复默认描述</Button>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
};
