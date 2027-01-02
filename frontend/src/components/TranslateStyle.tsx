import { useEffect, useRef, useState } from 'react';
import { Button, Form, Space, Typography, message } from 'antd';
import type { FormInstance } from 'antd';
import { TranslationOutlined, UndoOutlined } from '@ant-design/icons';
import { canTranslate, useStyleTranslations } from '../utils/styleTranslation';
import type { StyleTranslation } from '../utils/styleTranslation';

const FIELDS = ['name', 'description', 'prompt_content'] as const;

/** What the reader of a translated style should know. */
export const TranslationNotes: React.FC<{ translations: (StyleTranslation | undefined)[] }> = ({ translations }) => {
  const untranslated = translations.reduce((sum, item) => sum + (item?.untranslated ?? 0), 0);
  return (
    <>
      {translations.some(item => item?.list_replaced) && (
        <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
          中文禁用词对译文无效，已替换为当前语言中常见的套话。
        </Typography.Text>
      )}
      {untranslated > 0 && (
        <Typography.Text type="warning" style={{ display: 'block', fontSize: 12 }}>
          {`有 ${untranslated} 行未能完全翻译，仍含中文。`}
        </Typography.Text>
      )}
    </>
  );
};

/**
 * Translates the fields of a writing style form. Nothing is saved until the user saves the form.
 * Its dialog needs destroyOnHidden: removing the button stops the AI, so that a late answer does not reach the next form.
 */
export const TranslateStyle: React.FC<{ form: FormInstance }> = ({ form }) => {
  const values = Form.useWatch([], form) as Record<string, string | undefined> | undefined;
  const { translations, translate } = useStyleTranslations();
  const [percent, setPercent] = useState<number | null>(null);
  const [before, setBefore] = useState<Record<string, string | undefined> | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  const run = async () => {
    const original = form.getFieldsValue();
    const controller = new AbortController();
    request.current = controller;
    setPercent(0);
    try {
      const known = await translate(FIELDS.map(field => original[field]), {
        signal: controller.signal,
        onProgress: setPercent,
        // An incomplete translation from before is no answer to a new request.
        again: FIELDS.some(field => translations[original[field] ?? '']?.untranslated),
      });
      for (const field of FIELDS) {
        const source = original[field];
        // A field that the user changed meanwhile stays as it is.
        if (source && known[source] && form.getFieldValue(field) === source) form.setFieldValue(field, known[source].text);
      }
      setBefore(original);
    } catch (error) {
      if (!controller.signal.aborted) message.error(`翻译失败: ${error instanceof Error ? error.message : ''}`);
    } finally {
      setPercent(null);
    }
  };

  const restore = () => {
    form.setFieldsValue(before ?? {});
    setBefore(null);
  };

  if (!before && !canTranslate(...FIELDS.map(field => values?.[field]))) return null;
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 8, marginBottom: 12 }}>
      <div style={{ flex: '1 1 240px' }}>
        {before
          ? <TranslationNotes translations={FIELDS.map(field => translations[before[field] ?? ''])} />
          : <Typography.Text type="secondary" style={{ fontSize: 12 }}>译文只填入表单，保存后才会生效。</Typography.Text>}
      </div>
      <Space size={0}>
        {before && <Button type="link" size="small" icon={<UndoOutlined />} onClick={restore}>恢复原文</Button>}
        {percent !== null && <Button type="link" size="small" onClick={() => request.current?.abort()}>取消</Button>}
        {!before && (
          <Button type="link" size="small" icon={<TranslationOutlined />} loading={percent !== null} onClick={() => void run()}>
            {percent === null ? '翻译成当前语言' : `正在翻译... ${percent}%`}
          </Button>
        )}
      </Space>
    </div>
  );
};
