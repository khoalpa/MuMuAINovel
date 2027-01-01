import type { Character } from '../types';

// The model guesses whatever the description leaves out. The labels are those of the edit form.
export function missingDetails(character: Character): string[] {
  if (character.is_organization) return [];
  const details: [string, string | undefined][] = [
    ['年龄', character.age],
    ['性别', character.gender],
    ['外貌描写', character.appearance],
  ];
  return details.filter(([, value]) => !value?.trim()).map(([label]) => label);
}
