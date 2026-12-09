/** Where a record's cover goes, for one that has none: what kind of thing it is. */
import { BookOpen, Film, Hand, Headphones, Newspaper, ScrollText, type LucideIcon } from 'lucide-react';

const ICONS: Record<string, LucideIcon> = {
  audio: Headphones, braille: Hand, manuscript: ScrollText, serial: Newspaper, video: Film,
};

export function NoCover({ recordType }: { recordType: string }) {
  const Icon = ICONS[recordType] ?? BookOpen;
  return (
    <div className="w-16 h-20 rounded border border-lichen bg-stone/40 flex items-center justify-center" aria-hidden="true">
      <Icon size={24} className="text-archive" />
    </div>
  );
}
