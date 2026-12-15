import { useEffect, useState } from 'react';
import { Alert, Card, Tag } from 'antd';
import { taskEventsUrl } from '../api/tasks';

const OUTPUT_EVENTS = ['task.log', 'task.step.started', 'task.step.completed', 'task.completed', 'task.failed'];

/** 通过 SSE 展示任务实时日志，最多保留 800 行。 */
export function TaskLogViewer({ taskId, initialStatus, title = '构建与部署输出' }: {
  taskId: string;
  initialStatus: string;
  title?: string;
}) {
  const [lines, setLines] = useState<string[]>([]);
  const [status, setStatus] = useState(initialStatus);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    const stream = new EventSource(taskEventsUrl(taskId));
    const showOutput = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as { message: string; time: string };
      setLines((old) => [...old.slice(-799), '[' + payload.time + '] ' + payload.message]);
    };
    OUTPUT_EVENTS.forEach((name) => stream.addEventListener(name, showOutput));
    stream.addEventListener('task.status', (event: MessageEvent<string>) => {
      const payload = JSON.parse(event.data) as { status: string };
      setStatus(payload.status);
    });
    stream.onopen = () => setReconnecting(false);
    stream.onerror = () => setReconnecting(true);
    stream.addEventListener('task.closed', () => stream.close());
    return () => stream.close();
  }, [taskId]);

  return (
    <Card size="small" title={title} extra={<Tag>{status}</Tag>}>
      {reconnecting && <Alert type="info" showIcon message="日志连接中断，正在重连" />}
      <pre role="log" aria-label={title} style={{
        maxHeight: 360, overflow: 'auto', margin: 0, padding: 12, borderRadius: 6,
        whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: '#111927', color: '#e1e8f0',
      }}>
        {lines.length ? lines.join('\n') : '等待任务输出…'}
      </pre>
    </Card>
  );
}
