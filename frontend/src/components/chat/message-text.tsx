import Markdown from "react-markdown";

/** Model text rendered as markdown. react-markdown builds React elements and never injects
 * HTML; skipHtml drops any raw HTML in the text, and links are shown as plain text so model
 * or restaurant text can't send the user anywhere. */
export function MessageText({ text }: { text: string }) {
  return (
    <div className="space-y-2 text-sm leading-relaxed [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5">
      <Markdown
        skipHtml
        components={{
          a: ({ children }) => <span className="underline decoration-dotted">{children}</span>,
          img: () => null,
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
