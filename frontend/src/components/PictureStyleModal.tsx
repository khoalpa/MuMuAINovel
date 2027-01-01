import { useEffect, useState } from 'react';
import { Checkbox, Input, Modal, Radio, Spin, Typography, message } from 'antd';
import { displayText } from '../i18n/runtime';
import { characterApi } from '../services/api';

const LABELS: Record<string, string> = {
  default: '默认（半写实）',
  anime: '日本动漫',
  comic: '彩色漫画',
  watercolor: '水彩',
  ink: '水墨',
  oil: '油画',
  photo: '写实照片',
};

interface PictureStyleModalProps {
  projectId: string;
  /** How many pictures the app has drawn: only these can be drawn again. */
  drawnCount: number;
  onRedraw: () => void;
  onClose: () => void;
}

export const PictureStyleModal: React.FC<PictureStyleModalProps> = ({ projectId, drawnCount, onRedraw, onClose }) => {
  const [presets, setPresets] = useState<{ key: string; style: string }[]>([]);
  const [style, setStyle] = useState('');
  const [redraw, setRedraw] = useState(false);
  const [saving, setSaving] = useState(false);
  const defaultStyle = presets.find(preset => preset.key === 'default')?.style;

  useEffect(() => {
    let current = true;
    characterApi.getPictureStyle(projectId)
      .then(result => {
        if (!current) return;
        setPresets(result.presets);
        setStyle(result.style ?? result.presets.find(preset => preset.key === 'default')?.style ?? '');
      })
      .catch(() => undefined); // the request layer shows the reason
    return () => { current = false; };
  }, [projectId]);

  const save = async () => {
    setSaving(true);
    try {
      await characterApi.setPictureStyle(projectId, style.trim() === defaultStyle ? null : style);
      message.success('画风已保存');
      if (redraw) onRedraw();
      onClose();
    } catch {
      message.error('保存失败');
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      centered
      width={620}
      title="画风"
      okText={redraw ? '保存并重新绘制' : '保存'}
      cancelText="取消"
      okButtonProps={{ disabled: !style.trim() }}
      confirmLoading={saving}
      onOk={() => void save()}
      onCancel={onClose}
    >
      <Spin spinning={presets.length === 0}>
        <Radio.Group
          value={presets.find(preset => preset.style === style.trim())?.key ?? null}
          onChange={event => setStyle(presets.find(preset => preset.key === event.target.value)?.style ?? '')}
          style={{ display: 'flex', flexWrap: 'wrap', gap: '8px 16px', marginBottom: 12 }}
        >
          {presets.map(({ key }) => <Radio key={key} value={key}>{displayText(LABELS[key] ?? key)}</Radio>)}
        </Radio.Group>
        <Input.TextArea
          value={style}
          maxLength={500}
          autoSize={{ minRows: 2, maxRows: 6 }}
          onChange={event => setStyle(event.target.value)}
        />
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: '8px 0 0' }}>
          用于本项目的角色、组织和场景图像，封面不受影响。可以直接修改这段描述。
        </Typography.Paragraph>
        {drawnCount > 0 && (
          <Checkbox checked={redraw} onChange={event => setRedraw(event.target.checked)} style={{ marginTop: 16 }}>
            {`用此画风重新绘制已有的 ${drawnCount} 张图像（您上传的图像保持不变）`}
          </Checkbox>
        )}
      </Spin>
    </Modal>
  );
};
