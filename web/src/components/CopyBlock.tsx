import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Check, Copy} from 'lucide-react';
import {useState} from 'react';

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // insecure context or denied: fall back to a hidden textarea
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  }
}

/** A command or snippet the user copies into a terminal or config file. */
export function CopyBlock({label, text}: {label: string; text: string}) {
  const [done, setDone] = useState(false);
  return (
    <div className="lm-copyblock">
      <div className="lm-copyblock-label">{label}</div>
      <div className="lm-copyblock-body">
        <code>{text}</code>
        <IconButton
          label={done ? '복사했어요' : `${label} 복사`}
          tooltip={done ? '복사했어요' : '복사'}
          icon={<Icon icon={done ? Check : Copy} />}
          size="sm"
          variant="ghost"
          onClick={async () => {
            if (await copyText(text)) {
              setDone(true);
              setTimeout(() => setDone(false), 1600);
            }
          }}
        />
      </div>
    </div>
  );
}

export function mcpCommands(vault: string | null | undefined): Array<{label: string; text: string}> {
  const v = vault ? (/\s/.test(vault) ? `"${vault}"` : vault) : '<볼트 경로>';
  const vj = JSON.stringify(vault ?? '<볼트 경로>');
  return [
    {label: 'Claude Code', text: `claude mcp add lemory -- lemory mcp --vault ${v} --client claude-code`},
    {label: 'Claude Desktop', text: `claude mcp add lemory -- lemory mcp --vault ${v} --client claude-desktop`},
    {
      label: 'Cursor (.cursor/mcp.json)',
      text: `{"mcpServers": {"lemory": {"command": "lemory", "args": ["mcp", "--vault", ${vj}, "--client", "cursor"]}}}`,
    },
    {label: '다른 MCP 클라이언트', text: `lemory mcp --vault ${v} --client <이름>`},
  ];
}
