// Пайплайн API-тестов: на каждую сборку свой чистый стенд (compose.ci.yaml),
// тесты на 3.0.0 и 3.1.0-rc, JUnit-отчёты, отчёт Allure, уборка. Вся логика — в ci/run.sh,
// здесь только стадии и статусы. Настройка job: docs/jenkins-setup.md.
//
// Статусы: selftests или stable упали → FAILURE; код 2 (сбой инфраструктуры)
// в любой стадии → FAILURE; в rc есть упавшие тесты → UNSTABLE; отчёт Allure
// не опубликован из-за секретов, сбоя проверки или плагина → FAILURE.

// Имя compose-проекта сборки: префикс qabt-ci- (его проверяет ci/run.sh),
// имя job и номер сборки — у разных job и сборок проекты не пересекаются.
def projectName() {
    def job = env.JOB_NAME.toLowerCase().replaceAll('[^a-z0-9]+', '-')
    return "qabt-ci-${job}-${env.BUILD_NUMBER}"
}

// Причина плохого статуса: в лог и в описание сборки.
def addReason(String reason) {
    echo "ПРИЧИНА: ${reason}"
    env.CI_REASONS = env.CI_REASONS ? "${env.CI_REASONS}; ${reason}" : reason
    currentBuild.description = env.CI_REASONS
}

// Стадия и сборка — FAILURE с причиной, следующие стадии всё равно выполняются.
def failStage(String reason) {
    addReason(reason)
    catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
        error(reason)
    }
}

// Стадия без тестов (Prepare, Build): сбой останавливает пайплайн.
def runStep(String command, String what) {
    int code = sh(script: "sh ci/run.sh ${command}", returnStatus: true)
    if (code != 0) {
        addReason("${what}: сбой инфраструктуры (код ${code})")
        error("${what}: код ${code}")
    }
}

// Стадия с тестами. Отчёт публикуется, если он есть; статус решает пайплайн,
// а не плагин JUnit. Сбой не останавливает следующие стадии.
def runSuite(String command, String what, boolean failuresUnstable) {
    int code = sh(script: "sh ci/run.sh ${command}", returnStatus: true)
    String report = "reports/junit-${command}.xml"
    if (fileExists(report)) {
        junit testResults: report, skipMarkingBuildUnstable: true
    }
    if (code == 0) {
        return
    }
    if (code == 1 && failuresUnstable) {
        String reason = "${what}: есть упавшие тесты"
        addReason(reason)
        unstable(reason)
        return
    }
    failStage(code == 1 ? "${what}: есть упавшие тесты" : "${what}: сбой инфраструктуры (код ${code})")
}

// Отчёт Allure: ci/run.sh report объединяет результаты и ищет секреты,
// плагин публикует только проверенную папку. Коды — в шапке ci/run.sh.
def publishAllure() {
    int code = sh(script: 'sh ci/run.sh report', returnStatus: true)
    if (code == 3) {
        echo 'Результатов Allure нет — отчёт не публикуется, статус сборки решают тесты'
        return
    }
    if (code == 1) {
        failStage('Allure: в результатах найдены секреты, отчёт не опубликован')
        return
    }
    if (code != 0) {
        failStage("Allure: проверка на секреты не выполнена (код ${code}), отчёт не опубликован")
        return
    }
    try {
        // Без commandline: берётся единственный инструмент Allure из Manage Jenkins → Tools.
        allure([
            includeProperties: false,
            jdk: '',
            properties: [],
            reportBuildPolicy: 'ALWAYS',
            results: [[path: 'reports/allure-results']]
        ])
    } catch (org.jenkinsci.plugins.workflow.steps.FlowInterruptedException e) {
        throw e  // сборку остановили: это не сбой отчёта
    } catch (Throwable e) {
        // Throwable: без плагина шаг allure даёт NoSuchMethodError, а это не Exception.
        echo "Сбой публикации Allure: ${e}"
        failStage('Allure: отчёт не опубликован, сбой плагина или инструмента (см. лог)')
    }
}

pipeline {
    agent any

    triggers {
        // Сборка по push: вебхук GitHub → Jenkins (docs/jenkins-setup.md).
        githubPush()
    }

    options {
        timeout(time: 30, unit: 'MINUTES')
        // Артефакты сборки — только отчёт Allure: он хранится у последних 10 сборок.
        buildDiscarder(logRotator(numToKeepStr: '30', artifactNumToKeepStr: '10'))
        // Одна сборка за раз: общий тег образа тестов и нагрузка на Docker.
        disableConcurrentBuilds()
    }

    environment {
        COMPOSE_PROJECT_NAME = projectName()
        COMPOSE_FILE = 'compose.tests.yaml:compose.ci.yaml'
        STAND_IMAGE = 'qa-bookings-advanced:3.0.0'
        STAND_RC_IMAGE = 'qa-bookings-advanced:3.1.0-rc'
        // Попадает в блок Environment отчёта Allure.
        ALLURE_CI_BUILD = "Jenkins ${env.JOB_NAME} #${env.BUILD_NUMBER}"
    }

    stages {
        stage('Prepare') {
            steps {
                echo "Проект: ${env.COMPOSE_PROJECT_NAME}; стенд: ${env.STAND_IMAGE}, ${env.STAND_RC_IMAGE}"
                script { runStep('prepare', 'Prepare') }
            }
        }

        stage('Build') {
            steps {
                script { runStep('build', 'Build') }
            }
        }

        stage('Selftests') {
            steps {
                script { runSuite('selftests', 'Selftests', false) }
            }
        }

        // Gate: стабильная сборка должна пройти полностью; сбой — FAILURE,
        // но rc всё равно запускается, чтобы видеть оба результата.
        stage('Stable 3.0.0') {
            steps {
                script { runSuite('stable', 'Stable 3.0.0', false) }
            }
        }

        stage('RC 3.1.0-rc') {
            steps {
                script { runSuite('rc', 'RC 3.1.0-rc', true) }
            }
        }

        // И при упавших тестах: их сбой следующие стадии не останавливает.
        stage('Allure report') {
            steps {
                script { publishAllure() }
            }
        }
    }

    post {
        always {
            // Уборка: её сбой только в лог, на результат сборки не влияет.
            script {
                int code = sh(script: 'sh ci/run.sh down', returnStatus: true)
                if (code != 0) {
                    echo "ВНИМАНИЕ: уборка завершилась с кодом ${code}, проверьте docker ps -a"
                }
                // Плагин уже сохранил отчёт в папке сборки; в workspace не остаётся и того,
                // что не прошло проверку на секреты.
                code = sh(script: 'rm -rf reports/allure-results* allure-report', returnStatus: true)
                if (code != 0) {
                    echo 'ВНИМАНИЕ: папки Allure в workspace не удалены'
                }
            }
        }
    }
}
