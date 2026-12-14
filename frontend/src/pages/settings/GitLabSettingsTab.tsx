import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Descriptions,
  Input,
  Popconfirm,
  Space,
  Spin,
  Tag,
  Typography,
} from 'antd';
import { useState } from 'react';
import { errorMessage } from '../../api/client';
import { queryKeys } from '../../api/queryKeys';
import {
  clearGitLabSettings,
  getGitLabSettings,
  saveGitLabToken,
  testGitLabConnection,
} from '../../api/settings';
import { useAsyncAction } from '../../hooks/useAsyncAction';
import type { GitLabSettings, GitLabTestResponse } from '../../types/api';
import { formatDateTime } from '../../utils/format';
import { gitlabResultLabel } from '../../utils/labels';

function ResultTag({ code }: { code: GitLabSettings['last_test_result'] }) {
  if (!code) return <Tag>未测试</Tag>;
  return <Tag color={code === 'SUCCESS' ? 'success' : 'error'}>{gitlabResultLabel(code)}</Tag>;
}

export function GitLabSettingsTab() {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  // PAT 只保存在组件本地状态中，不进入全局 Store、浏览器存储、URL 或查询缓存键。
  const [token, setToken] = useState('');
  const [testResult, setTestResult] = useState<GitLabTestResponse | null>(null);

  const settingsQuery = useQuery({
    queryKey: queryKeys.gitlabSettings,
    queryFn: getGitLabSettings,
  });
  const settings = settingsQuery.data;

  const save = useAsyncAction(saveGitLabToken);
  const test = useAsyncAction(testGitLabConnection);
  const clearMutation = useMutation({
    mutationFn: clearGitLabSettings,
    onSuccess: async () => {
      setTestResult(null);
      message.success('GitLab 配置已清除');
      await queryClient.invalidateQueries({ queryKey: queryKeys.gitlabSettings });
    },
    onError: (err) => {
      message.error(errorMessage(err));
    },
  });

  const trimmedToken = token.trim();

  const onSave = async () => {
    try {
      const updated = await save.run(trimmedToken);
      setToken('');
      setTestResult(null);
      queryClient.setQueryData(queryKeys.gitlabSettings, updated);
      message.success('Token 已保存，请测试连接');
    } catch (err) {
      message.error(errorMessage(err));
    }
  };

  const onTest = async () => {
    const usingInput = trimmedToken.length > 0;
    try {
      const result = await test.run(usingInput ? trimmedToken : undefined);
      setTestResult(result);
      if (!usingInput) {
        // 只有测试已保存的 PAT 时后端才会更新最近测试结果。
        await queryClient.invalidateQueries({ queryKey: queryKeys.gitlabSettings });
      }
    } catch (err) {
      setTestResult(null);
      message.error(errorMessage(err));
    }
  };

  if (settingsQuery.isError) {
    return <Alert type="error" showIcon message={errorMessage(settingsQuery.error)} />;
  }
  if (settingsQuery.isPending) {
    return <Spin />;
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 720 }}>
      <Alert
        type="info"
        showIcon
        message="仅支持一个全局 GitLab Personal Access Token"
        description="建议使用专用的 GitLab 自动化服务账号创建 PAT（Scope 通常为 api）。连接测试只验证账号身份，身份认证成功不代表具备合并、Webhook 管理等权限，导入项目时会另行检查。"
      />

      <Descriptions
        bordered
        column={1}
        size="small"
        items={
          settings
            ? [
                { key: 'base_url', label: 'GitLab 地址', children: settings.base_url },
                {
                  key: 'configured',
                  label: '配置状态',
                  children: settings.configured ? (
                    <Tag color="success">已配置</Tag>
                  ) : (
                    <Tag>未配置</Tag>
                  ),
                },
                { key: 'token_hint', label: 'Token 标识', children: settings.token_hint ?? '—' },
                {
                  key: 'last_test_at',
                  label: '最近测试时间',
                  children: formatDateTime(settings.last_test_at),
                },
                {
                  key: 'last_test_result',
                  label: '最近测试结果',
                  children: <ResultTag code={settings.last_test_result} />,
                },
                { key: 'updated_by', label: '更新人', children: settings.updated_by ?? '—' },
                {
                  key: 'updated_at',
                  label: '更新时间',
                  children: formatDateTime(settings.updated_at),
                },
              ]
            : []
        }
      />

      <div>
        <Typography.Text strong>Personal Access Token</Typography.Text>
        <Input.Password
          style={{ marginTop: 8 }}
          aria-label="Personal Access Token"
          autoComplete="off"
          placeholder={settings?.configured ? '输入新的 Token 以替换当前配置' : '输入 Token'}
          value={token}
          onChange={(event) => setToken(event.target.value)}
          visibilityToggle={false}
        />
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 4 }}>
          输入框有值时“测试连接”测试本次输入的 Token，否则测试已保存的 Token。
        </Typography.Text>
      </div>

      <Space wrap>
        <Button
          type="primary"
          onClick={() => void onSave()}
          loading={save.pending}
          disabled={!trimmedToken}
        >
          {settings?.configured ? '替换 Token' : '保存 Token'}
        </Button>
        <Button
          onClick={() => void onTest()}
          loading={test.pending}
          disabled={!trimmedToken && !settings?.configured}
        >
          测试连接
        </Button>
        <Popconfirm
          title="确认清除 GitLab 配置？"
          description="清除后将无法执行 GitLab 相关操作，直到重新配置 Token。"
          okText="确认清除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={() => clearMutation.mutateAsync().catch(() => undefined)}
        >
          <Button danger loading={clearMutation.isPending} disabled={!settings?.configured}>
            清除配置
          </Button>
        </Popconfirm>
      </Space>

      {testResult && (
        <Alert
          type={testResult.success ? 'success' : 'error'}
          showIcon
          message={`测试结果：${gitlabResultLabel(testResult.result)}`}
          description={
            <>
              <div>{testResult.message}</div>
              {testResult.gitlab_username && <div>GitLab 用户：{testResult.gitlab_username}</div>}
              <div>测试时间：{formatDateTime(testResult.tested_at)}</div>
            </>
          }
        />
      )}
    </Space>
  );
}
