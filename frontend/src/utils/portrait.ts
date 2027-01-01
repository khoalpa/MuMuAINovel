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

/** As many as the server accepts for one scene. */
export const MAX_SCENE_CHARACTERS = 4;

/** IDs of the characters and organizations that a text names, people first. */
export function namedIn(text: string, characters: Character[]): string[] {
  return characters
    .filter(({ name }) => {
      const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      // Chinese has no spaces between words. Elsewhere "An" must not be found in "Anh".
      const pattern = /\p{Script=Han}/u.test(name) ? escaped : `(?<![\\p{L}\\p{N}])${escaped}(?![\\p{L}\\p{N}])`;
      return name !== '' && new RegExp(pattern, 'u').test(text);
    })
    .sort((a, b) => Number(a.is_organization) - Number(b.is_organization))
    .slice(0, MAX_SCENE_CHARACTERS)
    .map(character => character.id);
}
