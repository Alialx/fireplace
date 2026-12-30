import { Fragment } from "react";

/** Splits text into sentences, keeping the exact words. */
export const sentences = (text: string) => text.split(/(?<=[.!?])\s+(?=[A-Z`])/);

/** Text with `code` parts. */
export function Words({ text }: { text: string }) {
  return text.split("`").map((part, index) => <Fragment key={index}>{index % 2 ? <code>{part}</code> : part}</Fragment>);
}

export function Points({ text }: { text: string }) {
  return (
    <ul className="points">
      {sentences(text).map((sentence) => <li key={sentence}><Words text={sentence} /></li>)}
    </ul>
  );
}
