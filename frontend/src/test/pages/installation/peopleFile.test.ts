import { describe, expect, it } from 'vitest';
import { readPeople } from '../../../pages/installation/peopleFile';

const ANA = { email: 'ana@example.org', name: 'Ana Silva', role: 'member' };

describe('readPeople', () => {
  it.each([
    ['commas', 'email,name,role\nana@example.org,Ana Silva,member'],
    ['semicolons, as spreadsheets save them in much of Europe', 'email;name;role\r\nana@example.org;Ana Silva;member\r\n'],
    ['tabs', 'email\tname\trole\nana@example.org\tAna Silva\tmember'],
    ['columns in another order', 'Role,Name,Email\nmember,Ana Silva,ANA@example.org'],
    ['no heading', 'ana@example.org,Ana Silva,member'],
    ['no role', 'email,name\nana@example.org,Ana Silva'],
    ['a mark at the start, as Excel writes', '\uFEFFemail,name,role\nana@example.org,Ana Silva,member'],
    ['empty lines', 'email,name,role\n\nana@example.org,Ana Silva,\n\n'],
  ])('reads %s', (_, text) => {
    expect(readPeople(text)).toEqual({ people: [ANA], problems: [] });
  });

  it('reads quoted names that hold commas, quotes and line ends', () => {
    const { people } = readPeople('email,name\nana@example.org,"Silva, Ana ""Nita""\nJr"\nsam@example.org,Sam');
    expect(people.map((p) => p.name)).toEqual(['Silva, Ana "Nita"\nJr', 'Sam']);
  });

  it('says what is wrong with a line rather than guessing', () => {
    const { people, problems } = readPeople(
      'email,name,role\nana@example.org,Ana Silva,member\nnobody,X,\n,Y,\nz@example.org,,\nw@example.org,W,owner\nANA@example.org,Ana,',
    );
    expect(people).toEqual([ANA]);
    expect(problems).toEqual([
      'Line 3: “nobody” is not an email address',
      'Line 4: no email address',
      'Line 5: no name for z@example.org',
      'Line 6: “owner” is not a role; use member or admin',
      'Line 7: ana@example.org is there twice',
    ]);
  });

  it('finds no one in an empty file', () => {
    expect(readPeople('')).toEqual({ people: [], problems: [] });
  });
});
