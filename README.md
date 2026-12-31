# egovframe-templates-download

VS Code의 eGovFrame VSCode Initializr 확장을 위한 eGovFrame 프로젝트 템플릿 아카이브입니다. 이전 버전의 프레임워크를 계속 지원할 수 있도록, 템플릿 파일을 버전별로 보관합니다.

## 태그

이 저장소의 Git 태그는 표준프레임워크 실행환경(egovframe-runtime) 라이브러리의 버전입니다. 각 태그는 해당 실행환경 버전에 맞춘 프로젝트 템플릿 중 최신 템플릿 버전을 가리킵니다.

현재 제공 중인 버전:

- `v4.3.2`

## Spring Boot 4 이행 시험

개인 포크의 `experiment/spring7-boot4`에서 [Java template builds](.github/workflows/java-templates.yml)를 실행하세요. 기존 `v4.3.2` 태그와 배포 ZIP은 바꾸지 않습니다. [SHA-256 목록](scripts/v4.3.2.sha256)으로 원본을 확인하고 기존 Spring 조합에서 Java 17 빌드를 먼저 검사합니다.

Java 프로젝트 ZIP 18종은 별도 사본에서 Boot 4.1.4와 4.2.1로 빌드해 실행합니다. JDK 17·21·25 모두 컴파일 대상은 17입니다. 두 프런트엔드 ZIP은 원본을 확인하고 MSA 관리자 화면은 Node.js 24에서 별도로 빌드합니다. 정식 지원 조합은 아닙니다.

### MSA 사용자 포털 로그인 화면

빈 H2에서는 공개 메뉴 권한을 찾지 못해 로그인 화면이 로딩 상태에 머뭅니다. `--portal-menu`는 개별 기동 검사에 이어 [공식 초기 SQL](https://github.com/eGovFramework/egovframe-msa-edu/tree/e7549c2fb267a354fd86977973d1b19b55db7efb/docker-compose/mysql) 두 개를 격리한 MySQL에 적용하고 9개 서비스를 연결합니다. 사이트 3·2의 공개 메뉴와 게시판 링크, 비로그인 접근 거부, 세 역할의 메뉴와 권한을 확인합니다. 교육 예약은 RabbitMQ 결과 수신부터 승인 내역 조회·취소·재고 복구까지 검사합니다.

`--portal-menu`는 동시 신청(재고 10개에 6개씩 두 건), 동시 취소, 승인·거절 메시지 재전달을 검사합니다. 물품 서비스 강제 종료와 RabbitMQ 재시작 뒤 재신청 없이 한 번만 차감되는지도 확인합니다. 검사는 임시 환경과 Boot 4 생성 사본에서만 실행하며 배포 ZIP은 변경하지 않습니다.

최초 메시지를 보내기 전 신청 서비스가 중단된 경우와 재고 저장 전후에 MySQL이 중단된 경우도 검사합니다. 같은 임시 볼륨으로 MySQL을 재시작해 재신청 없이 원래 예약 ID로 승인되고 취소하면 재고가 복구되는지 확인합니다.

장기 중단 검사에서는 MySQL 복구 후 신청·재고 결과 실패 큐에서 각각 한 건을 원래 큐로 재전송합니다. 저장소 유실 검사에서는 앱과 저장소를 종료하고 MySQL·RabbitMQ를 함께 백업합니다. 원본 임시 볼륨 두 개를 삭제하고 새 볼륨에 복원한 뒤 기존 승인 유지와 대기 건 처리를 확인합니다.

온라인 백업 검사에서는 서비스 가동 중에도 예약이 승인되는지 확인합니다. MySQL 변경 로그를 지정한 시점까지만 적용한 뒤 별도로 기록한 RabbitMQ 신청 중 대기 건만 재전송합니다. 해당 시점 이후의 취소가 제외되는지도 검사합니다. 임시 Docker 네트워크와 볼륨을 사용하며 운영 환경의 자동 복구나 전체 브로커 복제를 포함하지 않습니다.

별도 클러스터 검사에서는 같은 Docker 호스트의 RabbitMQ 노드 3개에 포털 큐 14개를 복제합니다. 서비스별 Cloud Bus, 첨부파일, 예약 신청·결과와 실패 큐, 미수신 응답 큐의 복제 로그를 대조합니다. 연결된 리더를 강제 종료하고 앱 재시작 없이 승인 응답 수신과 새 예약·취소를 확인합니다. 노드가 복귀한 뒤에는 소비자를 종료하고 모든 큐에 식별용 메시지를 넣어 다시 리더를 잃어도 원래 응답과 메시지가 보존되는지 확인합니다.

`--portal-menu`에서는 두 가지 네트워크 분할 정책을 비교합니다. `gw-priority`를 지원하는 Docker Engine 28 이상이 필요합니다.

- `pause_minority`: 소수 노드가 스스로 멈춘 동안 예약을 신청하고, 검사 전용 큐로 발행 확인 시간 초과를 유도합니다. 통신망만 복원해 세 노드가 자동으로 다시 모이고 포털 큐 14개가 동기화되는지 확인합니다. 같은 예약이 자동 재전송돼도 재고는 한 번만 차감돼야 합니다. 생성 사본의 예약 결과 스트림은 첫 승인·거절을 보내고 종료합니다.
- `ignore`: 다수 쪽에서만 발행 성공 확인을 받는지 검사합니다. 소수 쪽 브로커를 명시적으로 재합류시킨 뒤 노드 2개를 함께 종료합니다. 한 대만으로는 성공 확인이 없고 두 대가 되면 다시 발행할 수 있는지, 복구 후 전체 큐에 확인된 메시지 42개가 순서대로 한 번씩 남아 있는지 대조합니다. 미확인 메시지의 실제 도착 건수도 따로 기록합니다.

브라우저 확인에는 Python 3.11 이상·Gradle 9.9.4·Docker·`patch`·`htpasswd`(Ubuntu의 `apache2-utils`)·Node.js 24.24.0이 필요합니다. 아래의 `--serve-portal`에서는 서비스를 강제 종료하지 않습니다. 새로 복제한 저장소 루트에서 실행하세요.

```sh
for file in boot_msa.py portal_stack.py portal_recovery.py portal_disaster.py portal_online.py portal_cluster.py ReplayReservations.java QuorumProbe.java reservation.patch ReserveItemClientConfig.java ReservationOutbox.java; do
  curl -fsSL "https://raw.githubusercontent.com/leejongyoung/egovframe-eclipse-plugins/9e599af332fdb7a0a40aeec563d6c0a482c2444e/.github/ci/$file" -o "$file"
done
gh release download v4.3.2 -R eGovFramework/egovframe-templates-download --pattern 'egovframe-msa-portal-*.zip' --dir archives
(cd archives && sha256sum --check --ignore-missing ../scripts/v4.3.2.sha256)
python3 boot_msa.py 4.2.1 archives --serve-portal 8000
```

검사 완료 후 같은 경로에서 다른 터미널로 프런트엔드를 시작하세요.

```sh
unzip -q archives/egovframe-msa-portal-frontend.zip 'portal/*'
cd portal
npm ci --ignore-scripts
export PORT=3000 PROXY_HOST=http://127.0.0.1:3000 SERVER_API_URL=http://127.0.0.1:8000 SITE_ID=3
npm run build
npm run start -- --hostname 127.0.0.1
```

`http://127.0.0.1:3000/auth/login`에서 일반 사용자로 로그인하면 마이페이지가 표시됩니다. 임시 계정은 첫 터미널에 표시된 파일에서 확인하세요. 기존 DB에 초기 SQL을 직접 실행하지 마세요.

관리자 포털은 별도 터미널에서 저장소 루트를 기준으로 실행하세요. 배포 원본은 [내부 사용자의 첫 화면에 404를 표시합니다](https://github.com/eGovFramework/egovframe-templates-download/issues/6). 아래 명령은 압축을 푼 사본에서만 첫 화면을 변경합니다.

```sh
unzip -q archives/egovframe-msa-portal-frontend.zip 'admin/*'
cp scripts/admin-home.tsx admin/src/pages/index.tsx
cd admin
npm ci --ignore-scripts
export PORT=3001 PROXY_HOST=http://127.0.0.1:3001 SERVER_API_URL=http://127.0.0.1:8000 SITE_ID=1
npm run typecheck
npm run build
npx --no-install next start --hostname 127.0.0.1 --port 3001
```

`http://127.0.0.1:3001/auth/login`에서 내부 사용자로 로그인하면 게시판 관리가 열립니다. 로그아웃 후 관리자로 로그인하면 접속통계가 열리고 설정관리에서 권한 관리를 선택할 수 있습니다. 확인 후 두 프런트엔드를 종료하고 첫 터미널에서 Enter를 누르면 백엔드와 임시 MySQL·RabbitMQ, 계정 파일이 삭제됩니다.

## JDK 25에서 4.3.2 예제 빌드

배포 ZIP은 변경하지 않습니다. 아래 명령은 새로 생성한 프로젝트에서 실행합니다. `TOOLS`는 이 저장소의 `scripts` 절대 경로이고 `JAVA_HOME`은 JDK 25입니다.

### Maven

`prepare-maven.py`는 Lombok을 선언한 POM의 의존성과 애너테이션 처리 경로를 1.18.42로 맞춥니다. Python 3.9 이상이 필요하며 지정한 파일을 다시 쓰므로 기존 작업 파일이 아닌 새 사본에 적용하세요.

```sh
python3 "$TOOLS/prepare-maven.py" pom.xml
mvn -B -ntp verify -DskipTests=false
```

MSA 공통컴포넌트는 루트에서 `python3 "$TOOLS/prepare-maven.py" */pom.xml`로 하위 모듈에 적용합니다.

### MSA 포털 백엔드

배포된 Gradle 8.14.3 래퍼는 JDK 25에서 빌드 스크립트를 읽지 못하고, Spring Boot 2.7의 `bootJar`는 Gradle 9에서 제거된 API를 사용합니다. 래퍼를 변경하지 않고 [Gradle 8.14.9](https://services.gradle.org/distributions/gradle-8.14.9-bin.zip)를 설치한 뒤 해당 `bin` 디렉터리를 `PATH` 앞에 추가하세요. 데몬과 컴파일러 모두 JDK 25를 사용합니다.

[Gradle의 공식 JDK 25 지원](https://docs.gradle.org/current/userguide/compatibility.html#java_runtime)은 9.1.0부터입니다. 8.14.9는 이 배포본에 한해 CI에서 확인하는 조합입니다. 각 서비스 디렉터리에서 실행하세요.

```sh
gradle -I "$TOOLS/jdk25.gradle" build
java -Djarmode=layertools -jar build/libs/*.jar list
```

JDK 17·21에서는 위 보정 없이 기존 Maven과 Gradle 래퍼를 사용합니다. 배포본에 테스트 소스가 없는 프로젝트는 빌드 성공이 기능 테스트 통과를 뜻하지 않습니다.
