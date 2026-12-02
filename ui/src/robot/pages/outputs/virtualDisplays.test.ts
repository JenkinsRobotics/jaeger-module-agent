import { expect, test } from 'vitest';
import { added, load, save } from './virtualDisplays.ts';

test('virtual displays are numbered, saved and read back, and bad saved data is dropped', () => {
  localStorage.clear();
  const two = added(added([], 512), 256);
  expect(two.map(d => d.name)).toEqual(['Display 1', 'Display 2']);
  expect(added([two[1]], 512)[1].name).toBe('Display 3');
  save(two);
  expect(load()).toEqual(two);
  localStorage.setItem('virtual-displays', '[{"id":"x","name":"n","size":7},"junk"]');
  expect(load()).toEqual([]);
  localStorage.setItem('virtual-displays', 'not json');
  expect(load()).toEqual([]);
});
