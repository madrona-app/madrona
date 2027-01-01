import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter, useNavigate } from 'react-router-dom';
import { ServerHead } from './ServerHead';

function Nav() {
  const navigate = useNavigate();
  return (
    <>
      <button onClick={() => { void navigate('/c/a?q=boat'); }}>search</button>
      <button onClick={() => { void navigate('/c/a/objects/1'); }}>object</button>
    </>
  );
}

const left = () => document.head.querySelectorAll('[data-page-head]').length;

describe('ServerHead', () => {
  beforeEach(() => {
    document.head.innerHTML =
      '<meta name="viewport" content="x"><link data-page-head rel="canonical" href="/c/a">'
      + '<meta data-page-head property="og:title" content="A">';
  });
  afterEach(() => { document.head.innerHTML = ''; });

  it('keeps the tags of the page that was loaded, searches included', () => {
    render(<MemoryRouter initialEntries={['/c/a']}><ServerHead /><Nav /></MemoryRouter>);
    expect(left()).toBe(2);
    fireEvent.click(screen.getByText('search'));
    expect(left()).toBe(2);
  });

  it('takes them out, and nothing else, when the visitor goes on to another page', () => {
    render(<MemoryRouter initialEntries={['/c/a']}><ServerHead /><Nav /></MemoryRouter>);
    fireEvent.click(screen.getByText('object'));
    expect(left()).toBe(0);
    expect(document.head.querySelector('meta[name="viewport"]')).not.toBeNull();
  });
});
