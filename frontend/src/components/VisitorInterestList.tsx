/**
 * A visitor's interests by kind, each with the objects that led to it. Staff
 * and the visitor see the same list, so it is the same component.
 */

import { Fragment } from 'react';
import { Link } from 'react-router-dom';
import type { InterestKind, InterestLabels, VisitorInterest } from '../lib/visitorInterests';

interface VisitorInterestListProps {
  interests: VisitorInterest[];
  labels: InterestLabels;
  /** Where an object's title leads; leave out to show titles unlinked. */
  objectHref?: (objectId: string) => string;
}

export function VisitorInterestList({ interests, labels, objectHref }: VisitorInterestListProps) {
  const kinds = [...new Set(interests.map((i) => i.kind))] as InterestKind[];
  return (
    <dl className="space-y-4 text-sm">
      {kinds.map((kind) => (
        <div key={kind}>
          <dt className="text-xs font-medium text-archive">{labels.kinds[kind]}</dt>
          <dd>
            <ul className="mt-1 space-y-1.5">
              {interests.filter((i) => i.kind === kind).map((interest) => (
                <li key={interest.record_id ?? interest.label}>
                  <span className="font-medium text-ink">{interest.label}</span>
                  <span className="block text-xs text-archive">
                    {interest.objects.map((object, i) => {
                      const title = object.title ?? object.object_number ?? object.object_id;
                      return (
                        <Fragment key={object.object_id}>
                          {i > 0 && ' · '}
                          {objectHref
                            ? <Link to={objectHref(object.object_id)} className="underline underline-offset-2 hover:text-ink">{title}</Link>
                            : title}
                          {` (${labels.how[object.how]})`}
                        </Fragment>
                      );
                    })}
                    {interest.object_count > interest.objects.length && ` · +${interest.object_count - interest.objects.length}`}
                  </span>
                </li>
              ))}
            </ul>
          </dd>
        </div>
      ))}
    </dl>
  );
}
