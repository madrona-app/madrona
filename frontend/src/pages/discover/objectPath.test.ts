import { describe, expect, it } from 'vitest';
import { objectPath } from './objectPath';

describe('objectPath', () => {
  it('uses the number, written for an address', () => {
    expect(objectPath('city', { object_number: '1985.12 a?', object_id: 'id-1' })).toBe('/c/city/objects/1985.12%20a%3F');
  });

  it('uses the id where there is no number, or it holds a slash', () => {
    expect(objectPath('city', { object_number: null, object_id: 'id-1' })).toBe('/c/city/objects/id-1');
    expect(objectPath('city', { object_number: '1985/12', object_id: 'id-1' })).toBe('/c/city/objects/id-1');
  });
});
