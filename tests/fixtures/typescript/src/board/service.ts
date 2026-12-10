import { Card } from "./card";

/** Moves cards between columns, e.g. on drag and drop. Second sentence. */
@Injectable()
export class BoardService {
  /** Creates the service. */
  constructor(private readonly api: Api) {}

  /** Moves a card to another column. */
  moveCard(id: string, to: string): Promise<void> { return Promise.resolve(); }

  /** Protected hook for subclasses. */
  protected onMoved(card: Card): void {}

  /** Private: excluded. */
  private audit(): void {}

  #secret(): void {}

  /** Underscore prefix is private by convention: excluded. */
  _internal(): void {}

  get count(): number { return 0; }

  /** A documented accessor is kept. */
  get name(): string { return ""; }

  /** Static factory. */
  static create<T extends Card>(seed: T, ...rest: T[]): BoardService { return new BoardService(null!); }

  // A line comment is not documentation.
  reset(): void {}
}

/** Base for column strategies. */
export abstract class ColumnStrategy<T> {
  /** Picks the target column. */
  abstract pick(card: T): string;
}

/** Shape of a board. */
export interface Board {
  id: string;
  /** Finds a column by id. */
  column(id: string): Column | undefined;
}

/** A card's identifier. */
export type CardId = string;

/** A generic result. */
export type Result<T, E = Error> = { ok: true; value: T } | { ok: false; error: E };

/** Swimlane priorities. */
export enum Priority { Low, High }

/** Not exported: excluded. */
class Hidden {}

function helper(): void {}

/** Exported later through an export clause. */
function laterExported(x: number): number { return x; }

export { laterExported };
export { Something } from "./elsewhere";
