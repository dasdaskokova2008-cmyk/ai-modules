import { useEffect, useState } from "react";
import { api } from "../api";
import type { Rule } from "../types";
import { Badge, Spinner } from "../components/ui";

const LABELS: [string, string, string][] = [
  ["Начало / Конец", "Овал", "Начало, Конец"],
  ["Действие", "Прямоугольник", "s := 0; i := 1   (несколько независимых присваиваний через «;» или с новой строки)"],
  ["Ввод", "Параллелограмм", "ввод a, b   ·   ввод x[i]"],
  ["Вывод", "Параллелограмм", "вывод s   ·   вывод \"Ответ:\", a + b"],
  ["Условие", "Ромб, ветви «Да»/«Нет»", "a > b   ·   a mod 2 = 0 и b <> 0   ·   не (x < 0)"],
  ["Выбор", "Ромб с двойной рамкой", "day   (на ветвях: «1, 2», «3», «иначе»)"],
  ["Начало цикла", "Первая строка — название, вторая — условие выхода до выполнения тела", "Цикл i → i > n"],
  ["Конец цикла", "Первая строка — условие выхода после выполнения тела, вторая — то же название", "i >= n → Цикл i"],
];

const OPS: [string, string][] = [
  [":=   =   ←", "присваивание (в прямоугольнике)"],
  ["+  -  *  /", "арифметика; «/» — всегда вещественное деление"],
  ["div  mod  (//  %)", "целочисленное деление и остаток (округление вниз, как в Python и КуМир)"],
  ["**  ^", "степень"],
  ["=  <>  <  >  <=  >=  (== != ≤ ≥ ≠)", "сравнения (в условии «=» — сравнение)"],
  ["и  или  не  (and or not && || !)", "логические операции"],
  ["abs sqrt min max floor ceil trunc pow", "функции"],
  ["a[i]", "элемент одномерного массива (индексы с 0, массив растёт сам)"],
  ["\"текст\"  «текст»", "строки"],
];

const PSEUDO = `начало
    ввод n
    s := 0
    для i от 1 до n делать
        если i mod 2 = 0 то
            s := s + i
        конец если
    конец для
    пока n > 0 делать
        n := n div 10
    конец пока
    повторять
        n := n + 1
    до n >= 5
    выбор n
        при 5, 6:
            вывод "пять или шесть"
        иначе:
            вывод "другое"
    конец выбора
    вывод s
конец`;

const SPEC = `n: int [1..10^5]                   одно целое число в строке
a: int[n] [-10^9..10^9]            n чисел в одной строке
x, y: float [0..1] precision=3     два вещественных числа
s: str [1..20] alphabet=abc        строка длиной 1..20 из букв a, b, c
v: int[1..50] [0..9]               массив случайной длины (длина не вводится)
w: int[n] [0..9] lines             n чисел — каждое на отдельной строке
k: int [1..5]; m: int [0..9]       два объявления в одной строке ввода`;

export function HelpPage() {
  const [rules, setRules] = useState<Rule[] | null>(null);
  const [categories, setCategories] = useState<Record<string, string>>({});
  useEffect(() => {
    api.rules().then((r) => { setRules(r.rules); setCategories(r.categories); }).catch(() => setRules([]));
  }, []);

  return (
    <div className="page stack">
      <h1>Справка</h1>
      <div className="card"><div className="card-head"><h2>Блоки и их подписи</h2></div>
        <div className="table-scroll"><table className="table"><thead><tr><th>Блок</th><th>Фигура</th><th>Пример подписи</th></tr></thead>
          <tbody>{LABELS.map(([a, b, c]) => <tr key={a}><td><b>{a}</b></td><td className="muted">{b}</td><td className="mono">{c}</td></tr>)}</tbody></table></div>
        <div className="card-body faint">Имена переменных — латиницей. Связь входит в блок только сверху. В одном прямоугольнике
          нельзя использовать переменную, изменённую в нём же: «i := i + 1; s := s + i» нужно разнести на два блока.</div>
      </div>
      <div className="card"><div className="card-head"><h2>Операции в выражениях</h2></div>
        <div className="table-scroll"><table className="table"><tbody>{OPS.map(([a, b]) => <tr key={a}><td className="mono" style={{ width: 320 }}>{a}</td><td>{b}</td></tr>)}</tbody></table></div>
      </div>
      <div className="grid-2">
        <div className="card"><div className="card-head"><h2>Псевдокод</h2></div>
          <div className="card-body"><pre className="codebox tall">{PSEUDO}</pre>
            <p className="faint" style={{ marginTop: 8 }}>В паре блоков цикла нужно хотя бы одно условие выхода. Как только оно становится истинным, выполнение переходит к блоку после цикла. «Повторять … до условие» проверяет условие после тела. «Стоп» досрочно завершает программу.</p></div></div>
        <div className="card" id="spec"><div className="card-head"><h2>Формат входных данных (InputSpec)</h2></div>
          <div className="card-body"><pre className="codebox tall">{SPEC}</pre>
            <p className="faint" style={{ marginTop: 8 }}>Одна строка спецификации — одна строка ввода. Длина массива пишется вплотную к типу (int[n]), диапазон значений — через пробел.</p></div></div>
      </div>
      <div className="card"><div className="card-head"><h2>Обучающие правила проверки схемы</h2><span className="faint">{rules?.length ?? ""}</span></div>
        {!rules ? <div className="card-body"><Spinner /></div> : (
          <div className="table-scroll"><table className="table" style={{ fontSize: 13 }}>
            <thead><tr><th>ID</th><th>Правило</th><th>Пример ошибки</th><th>Как правильно</th></tr></thead>
            <tbody>
              {rules.map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.id}<div>{r.severity === "error" ? <Badge kind="err">ошибка</Badge> : <Badge kind="warn">предупр.</Badge>}</div></td>
                  <td><b>{r.title}</b><div className="faint">{categories[r.category] ?? r.category}. {r.description}</div></td>
                  <td>{r.examples.bad}</td>
                  <td>{r.examples.good}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </div>
    </div>
  );
}
