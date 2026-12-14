/** Who an interlibrary loan is for, when it's needed, and what to say about it. */
import { Labelled } from './illUi';
import { fieldClass } from './illStyles';
import { todayHere, type ForWhomForm } from './illForWhom';

export default function IllForWhomFields({ form, onChange }: { form: ForWhomForm; onChange: (form: ForWhomForm) => void }) {
  const field = (key: keyof ForWhomForm, maxLength: number) => ({
    value: form[key], maxLength, className: fieldClass,
    onChange: (e: { target: { value: string } }) => onChange({ ...form, [key]: e.target.value }),
  });
  return (
    <>
      <fieldset>
        <legend className="text-sm font-medium text-ink mb-1">Who it’s for</legend>
        <p className="text-xs text-archive mb-2">Seen only by the borrowing library’s staff, and forgotten once the loan is over. All of it can be left out.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Labelled label="Name">{(ids) => <input {...ids} {...field('patron_name', 200)} autoComplete="off" />}</Labelled>
          <Labelled label="Card number">{(ids) => <input {...ids} {...field('patron_barcode', 80)} autoComplete="off" />}</Labelled>
          <Labelled label="Email">{(ids) => <input {...ids} type="email" {...field('patron_email', 255)} autoComplete="off" />}</Labelled>
          <Labelled label="Phone">{(ids) => <input {...ids} type="tel" {...field('patron_phone', 50)} autoComplete="off" />}</Labelled>
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <Labelled label="Needed by" hint="After this day, no other library is asked.">
          {(ids) => <input {...ids} type="date" min={todayHere()} {...field('needed_by', 10)} />}
        </Labelled>
        <Labelled label="Note to the lending library">{(ids) => <textarea {...ids} rows={2} {...field('note', 2000)} />}</Labelled>
        <Labelled label="Note for your own staff">{(ids) => <textarea {...ids} rows={2} {...field('staff_note', 5000)} />}</Labelled>
      </div>
    </>
  );
}
