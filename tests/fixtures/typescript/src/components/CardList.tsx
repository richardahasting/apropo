import React from "react";

/** Props for CardList. */
export interface CardListProps {
  cards: string[];
  onSelect?: (id: string) => void;
}

/** Renders the cards of one column. */
export function CardList({ cards, onSelect }: CardListProps) {
  return <ul>{cards.map((c) => <li key={c} onClick={() => onSelect?.(c)}>{c}</li>)}</ul>;
}

/** A memoized badge. */
export const Badge = React.memo(function Badge({ n }: { n: number }) {
  return <span>{n}</span>;
});

/** The default export of this file. */
export default function CardListPage() { return <CardList cards={[]} />; }
