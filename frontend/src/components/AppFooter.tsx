import { useState, useEffect } from 'react';
import { Typography, Space, Divider, Badge, Grid, theme } from 'antd';
import { GithubOutlined, CopyrightOutlined, ClockCircleOutlined } from '@ant-design/icons';
import { VERSION_INFO, getVersionString } from '../config/version';
import { checkLatestVersion } from '../services/versionService';

const { Text, Link } = Typography;
const { useBreakpoint } = Grid;

interface AppFooterProps {
  sidebarWidth?: number;
}

export default function AppFooter({ sidebarWidth = 0 }: AppFooterProps) {
  const screens = useBreakpoint();
  const isMobile = !screens.md;
  // 侧边栏占去部分宽度，所以有侧边栏时各档布局需要更宽的窗口
  const isCompact = sidebarWidth > 0 ? !screens.lg : isMobile;
  const showAllLinks = sidebarWidth > 0 ? screens.xl : screens.lg;
  const [hasUpdate, setHasUpdate] = useState(false);
  const [latestVersion, setLatestVersion] = useState('');
  const [releaseUrl, setReleaseUrl] = useState('');
  const { token } = theme.useToken();
  const alphaColor = (color: string, alpha: number) => `color-mix(in srgb, ${color} ${(alpha * 100).toFixed(0)}%, transparent)`;

  useEffect(() => {
    // 检查版本更新（每次都重新检查）
    const checkVersion = async () => {
      try {
        const result = await checkLatestVersion();
        setHasUpdate(result.hasUpdate);
        setLatestVersion(result.latestVersion);
        setReleaseUrl(result.releaseUrl);
      } catch {
        // 静默失败
      }
    };

    // 延迟3秒后检查，避免影响首次加载
    const timer = setTimeout(checkVersion, 3000);
    return () => clearTimeout(timer);
  }, []);

  // 原项目署名。检测到的新版本属于原项目，所以红点标在这里，而不是 AI Novel 的版本号上
  const upstreamCredit = (
    <Badge dot={hasUpdate}>
      <Link
        href={hasUpdate ? releaseUrl : VERSION_INFO.upstreamUrl}
        target="_blank"
        rel="noopener noreferrer"
        title={hasUpdate ? `原项目 MuMuAINovel 已发布 v${latestVersion}，点击查看` : undefined}
        style={{
          fontSize: isCompact ? 11 : 12,
          color: token.colorTextSecondary,
        }}
      >
        {`基于 ${VERSION_INFO.author} 的 MuMuAINovel`}
      </Link>
    </Badge>
  );

  // 计算左边距：桌面端有侧边栏时需要偏移
  const leftOffset = isMobile ? 0 : sidebarWidth;

  return (
    <div
      style={{
        position: 'fixed',
        bottom: 0,
        left: leftOffset,
        right: 0,
        backdropFilter: 'blur(20px) saturate(180%)',
        WebkitBackdropFilter: 'blur(20px) saturate(180%)',
        borderTop: `1px solid ${token.colorBorder}`,
        padding: isMobile ? '8px 12px' : '10px 16px',
        zIndex: 100,
        boxShadow: `0 -2px 16px ${alphaColor(token.colorText, 0.08)}`,
        backgroundColor: alphaColor(token.colorBgContainer, 0.82), // 半透明背景以支持 backdrop-filter
        transition: 'left 0.3s ease', // 平滑过渡
      }}
    >
      <div
        style={{
          maxWidth: 1400,
          margin: '0 auto',
          textAlign: 'center',
        }}
      >
        {isCompact ? (
          // 移动端和窄窗口：两行靠左，右侧留给固定在右下角的语言选择器（LanguagePicker）
          <div style={{ paddingRight: 126, textAlign: 'left', lineHeight: 1.5 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4, whiteSpace: 'nowrap' }}>
              <Text
                style={{
                  fontSize: 11,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 4,
                  color: token.colorPrimary,
                }}
                title="当前版本"
              >
                <strong style={{ color: token.colorText }}>{VERSION_INFO.projectName}</strong>
                <span>{getVersionString()}</span>
              </Text>
              <Divider type="vertical" style={{ margin: '0 4px', borderColor: token.colorBorder }} />
              <Link
                href={VERSION_INFO.githubUrl}
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  fontSize: 11,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 4,
                  color: token.colorTextSecondary,
                  // index.css 规定移动端链接最小 44px；负边距避免撑高页脚、遮住页面底部内容
                  margin: '-8px 0',
                }}
              >
                <GithubOutlined style={{ fontSize: 12 }} />
              </Link>
              <Text
                style={{
                  fontSize: 10,
                  color: token.colorTextTertiary,
                }}
              >
                <ClockCircleOutlined style={{ fontSize: 10, marginRight: 4 }} />
                {VERSION_INFO.buildTime}
              </Text>
            </div>
            {upstreamCredit}
          </div>
        ) : (
          // PC端：始终一行并居中，右侧至少留出语言选择器（LanguagePicker）的位置
          <div style={{ display: 'grid', gridTemplateColumns: '1fr auto minmax(130px, 1fr)' }}>
            <Space
              direction="horizontal"
              size={8}
              split={<Divider type="vertical" style={{ borderColor: token.colorBorder }} />}
              style={{ gridColumn: 2, whiteSpace: 'nowrap' }}
            >
              {/* 版本信息 */}
              <Text
                style={{
                  fontSize: 12,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  color: token.colorTextSecondary,
                }}
                title="当前版本"
              >
                <strong style={{ color: token.colorText }}>{VERSION_INFO.projectName}</strong>
                <span>{getVersionString()}</span>
              </Text>

              {/* 原项目 */}
              {upstreamCredit}

              {/* GitHub 链接 */}
              <Link
                href={VERSION_INFO.githubUrl}
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  fontSize: 12,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  color: token.colorTextSecondary,
                }}
              >
                <GithubOutlined style={{ fontSize: 13 }} />
                <span>GitHub</span>
              </Link>

              {/* LinuxDO 社区 */}
              {showAllLinks && (
                <Link
                  href={VERSION_INFO.linuxDoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    fontSize: 12,
                    color: token.colorTextSecondary,
                  }}
                >
                  LinuxDO 社区
                </Link>
              )}

              {/* 许可证 */}
              {showAllLinks && (
                <Link
                  href={VERSION_INFO.licenseUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    fontSize: 12,
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    color: token.colorTextSecondary,
                  }}
                >
                  <CopyrightOutlined style={{ fontSize: 11 }} />
                  <span>{VERSION_INFO.license}</span>
                </Link>
              )}

              {/* 更新时间 */}
              <Text
                style={{
                  fontSize: 12,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 4,
                  color: token.colorTextTertiary,
                }}
              >
                <ClockCircleOutlined style={{ fontSize: 12 }} />
                <span>{VERSION_INFO.buildTime}</span>
              </Text>
            </Space>
          </div>
        )}
      </div>

    </div>
  );
}