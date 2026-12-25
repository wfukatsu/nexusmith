# 日本語の長文と移行計画を含む架空の入力

2026年12月25日の10枚の検証用。実在する顧客や見積の情報は含みません。再現手順は[検証記録](README.md)にあります。

```json
{
  "alternative": "Plan B is the strongest fallback. It meets the budget but costs more for identical service.",
  "challenge": "Switching may require staff training. Both Plan B and Plan C include it in their quotes.",
  "comparison": {
    "options": [
      {
        "benefit": "Keeps the current provider.",
        "ref": "F-001",
        "risk": "Exceeds the annual budget."
      },
      {
        "benefit": "Preserves service within budget.",
        "ref": "F-002",
        "risk": "Costs more than Plan C for identical service terms."
      },
      {
        "benefit": "Lowest eligible cost for the same service.",
        "ref": "F-003",
        "risk": "Switching may require staff training, included in the quote."
      }
    ],
    "period": "Coming contract year",
    "selected": "F-003"
  },
  "fail": "Defer signing if revised terms put Plan C over budget or change the required service.",
  "flow": [
    "Compare service terms",
    "Check costs against cap",
    "Select Plan C",
    "Schedule transition"
  ],
  "metrics": [
    "F-001",
    "F-002",
    "F-003"
  ],
  "next": "The operations director should approve Plan C and schedule the transition and any staff training.",
  "nodes": {
    "CR-001": {
      "inputs": [
        "F-003",
        "F-004"
      ],
      "label": "All-in annual cost",
      "op": "le",
      "unit": "verdict"
    },
    "F-001": {
      "label": "Incumbent renewal",
      "source": "S002-2 terms.txt line-2 ae31f2ba37d6",
      "tax": "excluding",
      "unit": "JPY",
      "value": "600000"
    },
    "F-002": {
      "label": "Plan B",
      "source": "S003-2 quotes.txt line-2 211ea529a732",
      "tax": "excluding",
      "unit": "JPY",
      "value": "525000"
    },
    "F-003": {
      "label": "Plan C",
      "source": "S003-3 quotes.txt line-3 211ea529a732",
      "tax": "excluding",
      "unit": "JPY",
      "value": "510000"
    },
    "F-004": {
      "label": "All-in annual cost",
      "source": "S001-4 meeting.md line-4 504f9ae71f5d",
      "tax": "excluding",
      "unit": "JPY",
      "value": "550000"
    }
  },
  "owner": "Operations director",
  "pass": "現行と同じサービス範囲を確保することを条件に、移行手順と支援体制を確認し、最終見積の有効期限までに契約更新の方針を決める。",
  "question": "サービスの条件を保ちながら予算内で移行できるか",
  "roadmap": [
    {
      "after": [],
      "basis": "F-003",
      "id": "M01",
      "name": "範囲を確認",
      "period": "第1期"
    },
    {
      "after": [
        "M01"
      ],
      "basis": "F-003",
      "id": "M02",
      "name": "試行と検証",
      "period": "第2期"
    },
    {
      "after": [
        "M02"
      ],
      "basis": "F-003",
      "id": "M03",
      "name": "段階的な移行",
      "period": "第3期"
    },
    {
      "after": [
        "M03"
      ],
      "basis": "F-003",
      "id": "M04",
      "name": "移行後の確認",
      "period": "第4期"
    }
  ],
  "title": "保守契約更新と段階移行の検討",
  "topics": [
    "strategy",
    "finance",
    "research",
    "recommendation"
  ]
}
```
