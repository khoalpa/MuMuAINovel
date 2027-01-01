import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Collapse, Empty, Input, Modal, Space, Spin, Tag, Typography, message } from 'antd';
import { SyncOutlined } from '@ant-design/icons';
import { addressTermsApi, type AddressLine, type AddressReport } from '../services/api';
import type { Chapter } from '../types';

interface AddressCheckModalProps {
  /** Null hides the dialog. */
  chapter: Chapter | null;
  onClose: () => void;
  /** The text of the chapter or the number of open lines changed. */
  onChanged: () => void;
}

/** Whom each wrong word of an open line means: the speaker, the listener, or null for someone else. */
type Roles = (boolean | null)[];

const NEXT = new Map<boolean | null, boolean | null>([[false, true], [true, null], [null, false]]);

/** A wrong word of an open line, as it stands in the text. */
const wordAt = (line: AddressLine, index: number) => {
  const { start, end } = line.words![index];
  return (line.draft ?? line.line).slice(start, end).toLowerCase();
};

const suggested = (line: AddressLine): Roles => (line.words ?? []).map(word => word.speaker);

/** An open line cut at its wrong words, with the word to show in each place. */
function parts(line: AddressLine, roles: Roles) {
  const draft = line.draft ?? line.line;
  const words = line.words ?? [];
  return words.map(({ start, end }, index) => {
    const old = draft.slice(start, end);
    const role = roles[index];
    const word = role === null ? old : role ? line.own : line.call;
    return {
      before: draft.slice(index ? words[index - 1].end : 0, start),
      word: old[0] === old[0].toUpperCase() ? word[0].toUpperCase() + word.slice(1) : word,
      after: index === words.length - 1 ? draft.slice(end) : '',
    };
  });
}

/** The lines of a Vietnamese chapter with a wrong form of address: corrected ones, and those the user decides on. */
export const AddressCheckModal: React.FC<AddressCheckModalProps> = ({ chapter, onClose, onChanged }) => {
  const [report, setReport] = useState<AddressReport | null>(null);
  const [roles, setRoles] = useState<Record<string, Roles>>({});
  const [texts, setTexts] = useState<Record<string, string>>({}); // lines the user edits by hand
  const [loading, setLoading] = useState(false);
  const [checking, setChecking] = useState(false);
  const [saving, setSaving] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const id = chapter?.id;

  useEffect(() => {
    if (!id) return;
    let current = true;
    setReport(null);
    setRoles({});
    setTexts({});
    setLoading(true);
    addressTermsApi.getReport(id)
      .then(result => { if (current) setReport(result.report); })
      .catch(() => undefined) // the request layer shows the reason
      .finally(() => { if (current) setLoading(false); });
    return () => {
      current = false;
      request.current?.abort(); // closing the dialog stops the AI
    };
  }, [id]);

  const check = async () => {
    const controller = new AbortController();
    request.current = controller;
    setChecking(true);
    try {
      const result = await addressTermsApi.check(id!, controller.signal);
      setReport(result.report);
      setRoles({});
      setTexts({});
      onChanged();
    } catch (error) {
      if (!controller.signal.aborted) message.error(`检查称呼失败: ${error instanceof Error ? error.message : ''}`);
    } finally {
      setChecking(false);
    }
  };

  const resolve = async (line: AddressLine, text?: string) => {
    setSaving(line.id);
    try {
      setReport((await addressTermsApi.resolve(id!, line.id, text)).report);
      onChanged();
    } catch {
      message.error('保存失败');
    } finally {
      setSaving(null);
    }
  };

  /**
   * Change whom a word of a line means. Between two people, a word such as "em" nearly always stays with one
   * of them, whoever speaks, so the rest of the line and the lines below follow.
   */
  const switchRole = (line: AddressLine, index: number, role: boolean | null) => {
    const issues = report?.issues ?? [];
    setRoles(values => {
      const next = { ...values };
      for (const other of issues.slice(issues.indexOf(line))) {
        const same = other.speaker === line.speaker && other.listener === line.listener;
        if (!same && (other.speaker !== line.listener || other.listener !== line.speaker)) continue;
        next[other.id] = (values[other.id] ?? suggested(other)).map((old, at) => (
          wordAt(other, at) !== wordAt(line, index) ? old : same || role === null ? role : !role
        ));
      }
      return next;
    });
  };

  const who = (line: AddressLine) => `${line.speaker} → ${line.listener}: “${line.own}” – “${line.call}”`;
  const busy = checking || saving !== null;

  return (
    <Modal
      title={chapter ? `第${chapter.chapter_number}章的人物称呼` : ''}
      open={Boolean(chapter)}
      onCancel={onClose}
      width={720}
      centered
      styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
      footer={
        <Space>
          <Button onClick={onClose}>关闭</Button>
          <Button type={report ? 'default' : 'primary'} icon={<SyncOutlined />} loading={checking} disabled={loading || saving !== null} onClick={() => void check()}>
            {checking ? '正在检查...' : report ? '重新检查' : '开始检查'}
          </Button>
        </Space>
      }
    >
      <Spin spinning={loading}>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Typography.Text type="secondary">
            AI判断每句对白是谁对谁说的，再与称呼表核对。确定的错误自动修正，其余由您决定。称呼表在关系管理中。
          </Typography.Text>

          {!report && !loading && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本章还没有检查过" />}
          {report && report.pairs === 0 && (
            <Alert type="warning" showIcon message="本章人物之间没有已知的称呼，无法核对。请先添加角色关系或称呼。" />
          )}
          {report && report.pairs > 0 && report.issues.length === 0 && (
            <Alert type="success" showIcon message="没有需要确认的对白" />
          )}

          {report && report.issues.length > 0 && (
            <Typography.Text>点击带框的词，可在自称、称呼对方和原词之间切换。本句和下面这两人的对白中相同的词会一起切换。</Typography.Text>
          )}
          {report?.issues.map(line => {
            const chosen = roles[line.id] ?? suggested(line);
            const pieces = parts(line, chosen);
            const editing = line.id in texts;
            const text = texts[line.id] ?? pieces.map(piece => piece.before + piece.word + piece.after).join('');
            return (
              <Card key={line.id} size="small" title={who(line)}>
                <Space direction="vertical" style={{ width: '100%' }}>
                  <Typography.Text type="secondary">{line.line}</Typography.Text>
                  {editing ? (
                    <Input.TextArea
                      value={text}
                      autoSize
                      maxLength={4000}
                      disabled={busy}
                      onChange={event => setTexts(values => ({ ...values, [line.id]: event.target.value }))}
                    />
                  ) : (
                    <div style={{ lineHeight: 2 }}>
                      {pieces.map((piece, index) => (
                        <span key={index}>
                          {piece.before}
                          <Tag
                            color={chosen[index] === null ? undefined : 'blue'}
                            style={{ cursor: 'pointer', marginInline: 2, fontSize: 14 }}
                            title="点击更换称呼"
                            onClick={() => {
                              if (!busy) switchRole(line, index, NEXT.get(chosen[index])!);
                            }}
                          >
                            {piece.word}
                          </Tag>
                          {piece.after}
                        </span>
                      ))}
                    </div>
                  )}
                  <Space wrap>
                    <Button
                      type="primary"
                      size="small"
                      loading={saving === line.id}
                      disabled={busy || !text.trim() || text.trim() === line.line}
                      onClick={() => void resolve(line, text)}
                    >
                      替换原句
                    </Button>
                    <Button size="small" disabled={busy} onClick={() => void resolve(line)}>保留原句</Button>
                    {!editing && (
                      <Button size="small" type="link" disabled={busy} onClick={() => setTexts(values => ({ ...values, [line.id]: text }))}>
                        自行编辑
                      </Button>
                    )}
                  </Space>
                </Space>
              </Card>
            );
          })}

          {report && report.fixed.length > 0 && (
            <Collapse
              defaultActiveKey={report.issues.length ? [] : ['fixed']}
              items={[{
                key: 'fixed',
                label: `已自动修正 ${report.fixed.length} 句`,
                children: (
                  <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                    {report.fixed.map(line => (
                      <div key={line.id} style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
                        <div style={{ flex: 1 }}>
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{who(line)}</Typography.Text>
                          <div><Typography.Text delete type="secondary">{line.before}</Typography.Text></div>
                          <div>{line.line}</div>
                        </div>
                        <Button size="small" type="link" loading={saving === line.id} disabled={busy} onClick={() => void resolve(line, line.before)}>
                          恢复原句
                        </Button>
                      </div>
                    ))}
                  </Space>
                ),
              }]}
            />
          )}
        </Space>
      </Spin>
    </Modal>
  );
};
