import { Fragment } from 'react';
import type { InlineNode } from '../../lib/markdown';
import { headingId, parseInline, parseMarkdown } from '../../lib/markdown';

function Inline({ text }: { text: string }) {
  const nodes: InlineNode[] = parseInline(text);
  return (
    <>
      {nodes.map((node, index) => {
        if (node.type === 'code') {
          return (
            <code translate="no" key={index}>
              {node.text}
            </code>
          );
        }
        if (node.type === 'strong') return <strong key={index}>{node.text}</strong>;
        if (node.type === 'link') {
          return (
            <a key={index} href={node.href} rel="noreferrer noopener" target="_blank">
              {node.text}
            </a>
          );
        }
        return <Fragment key={index}>{node.text}</Fragment>;
      })}
    </>
  );
}

/**
 * Render a report body. HTML is never interpreted: `<script>` in the source
 * appears as the literal characters the author wrote.
 */
export function MarkdownView({ markdown }: { markdown: string }) {
  const blocks = parseMarkdown(markdown);
  return (
    <div className="ds-md-body">
      {blocks.map((block, index) => {
        if (block.type === 'heading') {
          const id = headingId(index);
          if (block.level === 1)
            return (
              <h1 id={id} key={index}>
                <Inline text={block.text} />
              </h1>
            );
          if (block.level === 2)
            return (
              <h2 id={id} key={index}>
                <Inline text={block.text} />
              </h2>
            );
          return (
            <h3 id={id} key={index}>
              <Inline text={block.text} />
            </h3>
          );
        }
        if (block.type === 'paragraph') {
          return (
            <p key={index}>
              <Inline text={block.text} />
            </p>
          );
        }
        if (block.type === 'code') {
          return (
            <pre
              className="ds-codeblock"
              role="region"
              aria-label="代码块"
              tabIndex={0}
              key={index}
            >
              <code translate="no">{block.text}</code>
            </pre>
          );
        }
        if (block.type === 'list') {
          const items = block.items.map((item, itemIndex) => (
            <li key={itemIndex}>
              <Inline text={item} />
            </li>
          ));
          return block.ordered ? <ol key={index}>{items}</ol> : <ul key={index}>{items}</ul>;
        }
        if (block.type === 'quote') {
          return (
            <blockquote key={index}>
              <Inline text={block.text} />
            </blockquote>
          );
        }
        if (block.type === 'hr') return <hr key={index} />;
        return (
          <table key={index}>
            <thead>
              <tr>
                {block.head.map((cell, cellIndex) => (
                  <th scope="col" key={cellIndex}>
                    <Inline text={cell} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => (
                    <td key={cellIndex}>
                      <Inline text={cell} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        );
      })}
    </div>
  );
}
