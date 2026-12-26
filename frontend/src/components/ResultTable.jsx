import { cell, label } from '../utils/format'

export default function ResultTable({ rows = [], columns, caption = 'Result table' }) {
  if (!rows.length) return <p className="table-empty">No rows to display.</p>
  const fields = columns || [...new Set(rows.flatMap((row) => Object.keys(row)))]
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={caption}>
    <table><thead><tr>{fields.map((field) => <th scope="col" key={field}>{columns ? field : label(field)}</th>)}</tr></thead>
      <tbody>{rows.map((row, index) => <tr key={index}>
        {fields.map((field) => <td key={field} className={typeof row[field] === 'number' ? 'numeric-cell' : ''}>{cell(row[field])}</td>)}
      </tr>)}</tbody>
    </table>
  </div>
}
