const LETTERS = /[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]/gi;

/** Same rule as is_vietnamese on the server: letters that no other language uses are frequent. */
export function isVietnamese(text?: string): boolean {
  const sample = (text ?? '').slice(0, 4000);
  return (sample.match(LETTERS)?.length ?? 0) * 30 > sample.length;
}
