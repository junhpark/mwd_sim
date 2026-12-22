// Every text of the UI. Code and comments are English; what the user reads is Korean.

export const S = {
  app: { title: "mwd-sim", subtitle: "천공 로그 시뮬레이터" },
  nav: {
    runs: "실행 목록",
    viewer: "보기",
    scenario: "시나리오",
    manual: "수동 조작",
    compare: "전략 비교",
  },
  common: {
    loading: "불러오는 중…",
    close: "닫기",
    cancel: "취소",
    yes: "있음",
    no: "없음",
    none: "–",
    retry: "다시 시도",
    notBuilt: "이 화면은 아직 준비 중입니다.",
    notFound: "찾는 화면이 없습니다.",
    toRuns: "실행 목록으로",
  },
  errors: {
    title: "오류",
    network: "서버에 닿지 못했습니다. mwd-sim serve가 돌고 있는지 확인하십시오.",
    unexpected: "화면에서 오류가 났습니다.",
  },
  runs: {
    title: "실행 목록",
    intro: "작업 공간의 실행입니다. 시뮬레이션, 수동 조작 기록, 가져온 로그가 함께 놓입니다.",
    empty: "아직 실행이 없습니다. 시나리오 화면에서 하나 만들어 실행하십시오.",
    newScenario: "새 시나리오",
    columns: {
      name: "이름",
      kind: "종류",
      engine: "엔진",
      holes: "공 수",
      truth: "정답",
      timeLog: "시간 로그",
      created: "만든 때",
      actions: "",
    },
    kind: { simulated: "시뮬레이션", manual: "수동 조작", imported: "가져온 로그" } as Record<
      string,
      string
    >,
    engine: { quasi_static: "준정적", time_domain: "시간 영역" } as Record<string, string>,
    open: "열기",
    download: "내려받기",
    remove: "지우기",
    confirmRemove: "지울까요?",
    removeYes: "지움",
    readOnly: "읽기 전용",
    readOnlyHint: "작업 공간 밖의 실행입니다. 지울 수 없습니다.",
    count: (n: number) => `실행 ${n}개`,
  },
  viewer: {
    title: "보기",
    noRun: "열어 둔 실행이 없습니다. 실행 목록에서 하나를 여십시오.",
  },
};
