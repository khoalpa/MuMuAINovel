import { useEffect } from 'react';
import { Modal } from 'antd';
import { formatNumber } from '../i18n/runtime';
import { setTokenLimitDialog } from '../utils/tokenLimit';

/** Shown when the token limit cut off an answer. See offerHigherLimit. */
export default function TokenLimitDialog() {
  const [modal, holder] = Modal.useModal();

  useEffect(() => {
    const above = { centered: true, zIndex: 10001 }; // the loading overlay is at 9999
    setTokenLimitDialog((limit, suggested) => new Promise(resolve => {
      if (suggested) {
        modal.confirm({
          ...above,
          title: `回答在 ${formatNumber(limit)} 个 Token 处被截断`,
          content: `把上限提高到 ${formatNumber(suggested)} 后重试。新的上限会保存到设置中。`,
          okText: '提高并重试',
          cancelText: '暂不',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      } else {
        modal.warning({
          ...above,
          title: '回答被截断',
          content: '模型没有更多空间，提高上限也没有用。请减少每次生成的数量（例如更少的章节），或换用上下文更大的模型。',
          okText: '知道了',
          onOk: () => resolve(false),
          onCancel: () => resolve(false),
        });
      }
    }));
    return () => setTokenLimitDialog(undefined);
  }, [modal]);

  return holder;
}
