import { useEffect, useState } from 'react';
import { Button, Form, Space, Typography, type FormInstance } from 'antd';
import { formatNumber } from '../i18n/runtime';
import { getTokenLimitAdvice, type TokenLimitAdvice } from '../utils/tokenLimit';

const { Text } = Typography;

/** Under the field for the token limit: whether its value fits the model in the same form, and a better one. */
export default function TokenLimitHint({ form }: { form: FormInstance }) {
  const provider = Form.useWatch('api_provider', form);
  const url = Form.useWatch('api_base_url', form);
  const model = Form.useWatch('llm_model', form);
  const value = Form.useWatch('max_tokens', form);
  const [advice, setAdvice] = useState<TokenLimitAdvice>();

  useEffect(() => {
    setAdvice(undefined);
    if (!model) return;
    let stale = false;
    const timer = setTimeout(async () => {
      const found = await getTokenLimitAdvice({
        provider,
        api_key: form.getFieldValue('api_key'),
        api_base_url: url,
        llm_model: model,
      }).catch(() => undefined);
      if (!stale) setAdvice(found);
    }, 600);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [form, provider, url, model]);

  if (!advice || !value) return null;
  const { suggested, need, ceiling } = advice;
  if (!suggested || !ceiling) {
    return <Text type="secondary" style={{ fontSize: 12 }}>该服务没有提供模型的上限，因此暂无建议。回答被截断时会提醒您。</Text>;
  }

  const low = value < Math.min(need, suggested);
  const high = value > ceiling;
  return (
    <div style={{ fontSize: 12, marginTop: 4 }}>
      <Space size={8} wrap>
        {low && <Text type="warning" style={{ fontSize: 12 }}>回答可能会被截断。</Text>}
        {high && <Text type="warning" style={{ fontSize: 12 }}>超出了模型的剩余空间。</Text>}
        {!low && !high && <Text type="success" style={{ fontSize: 12 }}>适合这个模型。</Text>}
        {(low || high) && (
          <Button size="small" onClick={() => form.setFieldValue('max_tokens', suggested)}>
            {`使用 ${formatNumber(suggested)}`}
          </Button>
        )}
      </Space>
      <div>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {`最长的任务（如一次生成多个角色）约需 ${formatNumber(need)} 个 Token，包含思考部分。这个模型最多可回答约 ${formatNumber(ceiling)} 个。`}
        </Text>
      </div>
    </div>
  );
}
