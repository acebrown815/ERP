"use client";

import { EditorContent, useEditor, useEditorState, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import {
  Bold,
  Code,
  Heading3,
  Italic,
  Link as LinkIcon,
  List,
  ListOrdered,
  type LucideIcon,
  Quote,
  Redo2,
  Strikethrough,
  Underline,
  Undo2,
} from "lucide-react";
import { useEffect } from "react";

import { cn } from "@/lib/utils";

type Props = {
  id?: string;
  /** The field's name for screen readers (a <label> can't point at the editable area). */
  label: string;
  value: string;
  onChange: (html: string) => void;
  disabled?: boolean;
  /** "list": a list of short items (a plan), with text formatting only: no headings, quotes or code blocks. */
  variant?: "full" | "list";
  /** Height of the writing area before it grows, in lines. */
  minRows?: number;
  "aria-invalid"?: boolean;
};

/** A rich-text field. Gives HTML ("" when empty), which the API cleans before storing it (app/core/rich_text.py). */
export function RichTextEditor({ id, label, value, onChange, disabled, variant = "full", minRows = 6, ...rest }: Props) {
  const list = variant === "list";
  const editor = useEditor({
    immediatelyRender: false, // rendered on the server too; the editor starts in the browser
    extensions: [
      StarterKit.configure({
        heading: list ? false : { levels: [3, 4] },
        blockquote: list ? false : undefined,
        codeBlock: list ? false : undefined,
        horizontalRule: list ? false : undefined,
        // A click below the list lands in its last item: no empty paragraph kept after the list, and no gap cursor.
        trailingNode: list ? false : undefined,
        gapcursor: list ? false : undefined,
        link: { openOnClick: false, autolink: true, defaultProtocol: "https", protocols: ["http", "https", "mailto"] },
      }),
    ],
    content: value,
    editable: !disabled,
    editorProps: {
      attributes: {
        ...(id ? { id } : {}),
        class: "rich-text min-h-[var(--rt-min)] px-3 py-2 outline-none",
        role: "textbox",
        "aria-multiline": "true",
        "aria-label": label,
        ...(rest["aria-invalid"] ? { "aria-invalid": "true" } : {}),
      },
    },
    onUpdate: ({ editor }) => onChange(editor.isEmpty ? "" : editor.getHTML()),
  });

  useEffect(() => {
    editor?.setEditable(!disabled);
  }, [editor, disabled]);

  return (
    <div
      className={cn(
        "rounded-md border bg-card shadow-xs transition-colors focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/30",
        disabled && "bg-muted/40 opacity-80",
        rest["aria-invalid"] && "border-destructive",
      )}
      style={{ "--rt-min": `${minRows * 1.5}rem` } as React.CSSProperties}
    >
      {editor && !disabled && <Toolbar editor={editor} list={list} />}
      {editor ? (
        <EditorContent editor={editor} />
      ) : (
        // Until the editor starts: the saved text, so the page doesn't jump.
        <RichText value={value} className="min-h-[var(--rt-min)] px-3 py-2" />
      )}
    </div>
  );
}

function Toolbar({ editor, list }: { editor: Editor; list: boolean }) {
  const s = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive("bold"),
      italic: e.isActive("italic"),
      underline: e.isActive("underline"),
      strike: e.isActive("strike"),
      code: e.isActive("code"),
      heading: e.isActive("heading", { level: 3 }),
      bullet: e.isActive("bulletList"),
      ordered: e.isActive("orderedList"),
      quote: e.isActive("blockquote"),
      link: e.isActive("link"),
      undo: e.can().undo(),
      redo: e.can().redo(),
    }),
  });
  const chain = () => editor.chain().focus();
  const setLink = () => {
    const current = editor.getAttributes("link").href as string | undefined;
    const url = window.prompt("Link address (leave empty to remove the link)", current ?? "https://");
    if (url === null) return;
    if (!url.trim() || url.trim() === "https://") chain().extendMarkRange("link").unsetLink().run();
    else chain().extendMarkRange("link").setLink({ href: url.trim() }).run();
  };

  return (
    <div role="toolbar" aria-label="Formatting" className="flex flex-wrap items-center gap-0.5 border-b px-1.5 py-1">
      <Tool icon={Bold} label="Bold (Ctrl+B)" active={s.bold} onClick={() => chain().toggleBold().run()} />
      <Tool icon={Italic} label="Italic (Ctrl+I)" active={s.italic} onClick={() => chain().toggleItalic().run()} />
      <Tool icon={Underline} label="Underline (Ctrl+U)" active={s.underline} onClick={() => chain().toggleUnderline().run()} />
      <Tool icon={Strikethrough} label="Strikethrough" active={s.strike} onClick={() => chain().toggleStrike().run()} />
      {list && <Tool icon={Code} label="Code" active={s.code} onClick={() => chain().toggleCode().run()} />}
      <Divider />
      {!list && <Tool icon={Heading3} label="Heading" active={s.heading} onClick={() => chain().toggleHeading({ level: 3 }).run()} />}
      <Tool icon={List} label="Bulleted list" active={s.bullet} onClick={() => chain().toggleBulletList().run()} />
      <Tool icon={ListOrdered} label="Numbered list" active={s.ordered} onClick={() => chain().toggleOrderedList().run()} />
      {!list && <Tool icon={Quote} label="Quote" active={s.quote} onClick={() => chain().toggleBlockquote().run()} />}
      <Tool icon={LinkIcon} label="Link" active={s.link} onClick={setLink} />
      <Divider />
      <Tool icon={Undo2} label="Undo (Ctrl+Z)" disabled={!s.undo} onClick={() => chain().undo().run()} />
      <Tool icon={Redo2} label="Redo (Ctrl+Shift+Z)" disabled={!s.redo} onClick={() => chain().redo().run()} />
    </div>
  );
}

function Tool({ icon: Icon, label, active, disabled, onClick }: { icon: LucideIcon; label: string; active?: boolean; disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active}
      disabled={disabled}
      onMouseDown={(e) => e.preventDefault()} // keep the selection in the editor
      onClick={onClick}
      className={cn(
        "inline-flex size-7 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40",
        active && "bg-primary/10 text-primary",
      )}
    >
      <Icon className="size-4" aria-hidden />
    </button>
  );
}

const Divider = () => <span className="mx-1 h-5 w-px bg-border" aria-hidden />;

/** Saved rich text, read-only. Everything stored is HTML cleaned by the API (older plain text was converted by
 * migration 0020), so it is shown as it is. */
export function RichText({ value, className }: { value: string; className?: string }) {
  return <div className={cn("rich-text", className)} dangerouslySetInnerHTML={{ __html: value }} />;
}

/** One saved line of rich text, such as a plan item, inside other text. */
export function RichInline({ value, className }: { value: string; className?: string }) {
  return <span className={cn("rich-text", className)} dangerouslySetInnerHTML={{ __html: value }} />;
}
