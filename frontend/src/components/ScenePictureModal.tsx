import { useCallback, useEffect, useState } from 'react';
import { Alert, Avatar, Button, Empty, Form, Image, Input, Modal, Popconfirm, Segmented, Select, Spin, Typography, message, theme } from 'antd';
import { BankOutlined, DeleteOutlined, DownloadOutlined, PictureOutlined, UserOutlined } from '@ant-design/icons';
import { progressText } from '../i18n/progress';
import { joinList } from '../i18n/runtime';
import { scenePictureApi, type ScenePicture } from '../services/api';
import type { TaskStatus } from '../services/backgroundTaskService';
import { useStore } from '../store';
import { eventBus, EventNames } from '../store/eventBus';
import type { Chapter } from '../types';
import { MAX_SCENE_CHARACTERS, namedIn } from '../utils/portrait';

interface ScenePictureModalProps {
  projectId: string;
  /** Null hides the dialog. It stays mounted to follow the pictures that are being drawn. */
  chapter: Chapter | null;
  onClose: () => void;
}

export const ScenePictureModal: React.FC<ScenePictureModalProps> = ({ projectId, chapter, onClose }) => {
  const { token } = theme.useToken();
  const { characters, chapters } = useStore();
  const [pictures, setPictures] = useState<ScenePicture[]>([]);
  const [loading, setLoading] = useState(false);
  const [scenes, setScenes] = useState<string[]>([]);
  const [wholeProject, setWholeProject] = useState(false);
  const [description, setDescription] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [sending, setSending] = useState(false);
  const [drawing, setDrawing] = useState<Record<string, string>>({}); // task -> chapter
  const chapterId = chapter?.id;

  const load = useCallback(async () => {
    try {
      setPictures(await scenePictureApi.list(projectId));
    } catch {
      message.error('加载场景图像失败');
    }
  }, [projectId]);

  useEffect(() => {
    if (!chapterId) return;
    let current = true;
    setScenes([]);
    setDescription('');
    setSelected([]);
    setWholeProject(false);
    setLoading(true);
    void load().finally(() => { if (current) setLoading(false); });
    scenePictureApi.suggestions(chapterId)
      .then(result => { if (current) setScenes(result); })
      .catch(() => undefined); // the request layer shows the reason
    return () => { current = false; };
  }, [chapterId, load]);

  useEffect(() => {
    const handleTaskSettled = (payload?: unknown) => {
      const task = (payload as { task?: TaskStatus } | undefined)?.task;
      if (task?.task_type !== 'scene_generate' || task.project_id !== projectId) return;
      setDrawing(tasks => Object.fromEntries(Object.entries(tasks).filter(([id]) => id !== task.id)));
      if (task.status === 'failed') message.error(progressText(task.error_message));
      else if (task.status === 'completed') {
        message.success(progressText(task.status_message));
        void load();
      }
    };
    eventBus.on(EventNames.BACKGROUND_TASK_SETTLED, handleTaskSettled);
    return () => eventBus.off(EventNames.BACKGROUND_TASK_SETTLED, handleTaskSettled);
  }, [projectId, load]);

  if (!chapter) return null;

  const ofChapter = pictures.filter(picture => picture.chapter_id === chapter.id);
  const shown = wholeProject ? pictures : ofChapter;
  const isDrawing = Object.values(drawing).includes(chapter.id);
  const withoutPicture = characters.filter(item => selected.includes(item.id) && !item.avatar_url?.startsWith('/api/'));

  const chooseScene = (index: number) => {
    setDescription(scenes[index]);
    setSelected(namedIn(scenes[index], characters));
  };

  const draw = async () => {
    setSending(true);
    try {
      const task = await scenePictureApi.draw({
        project_id: projectId, chapter_id: chapter.id, character_ids: selected, description,
      });
      setDrawing(tasks => ({ ...tasks, [task.task_id]: chapter.id }));
      eventBus.emit(EventNames.BACKGROUND_TASK_CREATED, { projectId, taskId: task.task_id });
    } catch {
      message.error('无法开始绘制');
    } finally {
      setSending(false);
    }
  };

  const remove = async (picture: ScenePicture) => {
    try {
      await scenePictureApi.remove(picture.id);
      message.success('图像已删除');
      await load();
    } catch {
      message.error('删除失败');
    }
  };

  return (
    <Modal
      open
      centered
      width={920}
      title={`第 ${chapter.chapter_number} 章的场景图像`}
      onCancel={onClose}
      styles={{ body: { maxHeight: 'calc(100vh - 200px)', overflowY: 'auto', overflowX: 'hidden', marginInline: -12, paddingInline: 12 } }}
      footer={
        <Button
          type="primary"
          icon={<PictureOutlined />}
          loading={isDrawing || sending}
          disabled={!description.trim()}
          onClick={() => void draw()}
        >
          {isDrawing ? '正在绘制...' : '绘制场景'}
        </Button>
      }
    >
      <Form layout="vertical">
        {scenes.length > 0 && (
          <Form.Item label="从章节规划中选择场景">
            <Select
              placeholder="选择后可继续修改描述"
              value={scenes.includes(description) ? scenes.indexOf(description) : undefined}
              onChange={chooseScene}
              options={scenes.map((scene, index) => ({ value: index, label: scene }))}
              optionRender={option => <span style={{ whiteSpace: 'normal' }}>{option.label}</span>}
            />
          </Form.Item>
        )}
        <Form.Item label="场景描述" required>
          <Input.TextArea
            value={description}
            maxLength={2000}
            autoSize={{ minRows: 3, maxRows: 8 }}
            placeholder="谁在哪里、正在做什么、光线和氛围如何。只描述画面中看得见的内容。"
            onChange={event => setDescription(event.target.value)}
          />
        </Form.Item>
        <Form.Item
          label={`画面中的角色和组织（最多 ${MAX_SCENE_CHARACTERS} 个）`}
          extra="角色会保持各自图像中的面部、发型和服装，组织的图像用作场所。画风在角色页面设置。"
        >
          <Select
            mode="multiple"
            value={selected}
            maxCount={MAX_SCENE_CHARACTERS}
            optionFilterProp="label"
            onChange={setSelected}
            options={characters.map(item => ({ value: item.id, label: item.name }))}
            optionRender={option => {
              const item = characters.find(character => character.id === option.value);
              return (
                <>
                  <Avatar
                    size={24}
                    shape="square"
                    src={item?.avatar_url || undefined}
                    icon={item?.is_organization ? <BankOutlined /> : <UserOutlined />}
                  /> {option.label}
                </>
              );
            }}
          />
        </Form.Item>
        {withoutPicture.length > 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message={`${joinList(withoutPicture.map(item => item.name))} 还没有在应用中保存的图像，只能按文字资料绘制，每次的长相可能不同。建议先在角色页面绘制图像。`}
          />
        )}
      </Form>

      <Segmented
        value={wholeProject}
        onChange={setWholeProject}
        options={[
          { value: false, label: `本章图像 (${ofChapter.length})` },
          { value: true, label: `整个项目 (${pictures.length})` },
        ]}
        style={{ marginBottom: 12 }}
      />
      <Spin spinning={loading}>
        {shown.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有场景图像" />
        ) : (
          <Image.PreviewGroup>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(min(260px, 100%), 1fr))', gap: 16 }}>
              {shown.map(picture => {
                const number = chapters.find(item => item.id === picture.chapter_id)?.chapter_number;
                return (
                  <div key={picture.id}>
                    <Image
                      src={picture.url}
                      alt={picture.description}
                      width="100%"
                      style={{ aspectRatio: '3 / 2', objectFit: 'cover', borderRadius: token.borderRadiusLG }}
                    />
                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: 4, marginTop: 4 }}>
                      <Typography.Paragraph
                        type="secondary"
                        ellipsis={{ rows: 2, tooltip: picture.description }}
                        style={{ flex: 1, fontSize: 12, margin: 0 }}
                      >
                        {wholeProject && number ? `第 ${number} 章：${picture.description}` : picture.description}
                      </Typography.Paragraph>
                      <Button
                        type="text"
                        size="small"
                        title="下载"
                        icon={<DownloadOutlined />}
                        href={picture.url}
                        download={`scene-${number ?? 0}-${picture.id.slice(0, 8)}.jpg`}
                      />
                      <Popconfirm title="确定删除这张图像吗？" okText="删除" cancelText="取消" onConfirm={() => remove(picture)}>
                        <Button type="text" size="small" danger title="删除" icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </div>
                  </div>
                );
              })}
            </div>
          </Image.PreviewGroup>
        )}
      </Spin>
    </Modal>
  );
};
