// Declarative Jenkins Pipeline for Hey Chatbot Monorepo
// Covers:
//   1. Secret-leak & shell syntax checks
//   2. Python 3.12 unit tests (cloud-backend & desktop-client) + SAM validation
//   3. Windows portable HeyChatbot.exe build (on 'windows' agent)
//   4. Android installable APK build (debug + optional signed release)
//   5. AWS SAM build & deploy to ap-south-1 (EC2 IAM role or Jenkins AWS credentials)

pipeline {
    agent any

    options {
        timestamps()
        ansiColor('xterm')
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '15', artifactNumToKeepStr: '10'))
    }

    parameters {
        choice(
            name: 'ENVIRONMENT',
            choices: ['prod', 'staging', 'dev'],
            description: 'Target AWS SAM deployment stage'
        )
        string(
            name: 'AWS_REGION',
            defaultValue: 'ap-south-1',
            description: 'AWS deployment region'
        )
        booleanParam(
            name: 'DEPLOY_AWS',
            defaultValue: false,
            description: 'Deploy cloud-backend via AWS SAM'
        )
        booleanParam(
            name: 'BUILD_WINDOWS_EXE',
            defaultValue: true,
            description: 'Build standalone HeyChatbot.exe on a Windows Jenkins agent'
        )
        booleanParam(
            name: 'BUILD_ANDROID_APK',
            defaultValue: true,
            description: 'Build Android APK in mobile-android/'
        )
    }

    environment {
        AWS_DEFAULT_REGION = "${params.AWS_REGION}"
        PIP_DISABLE_PIP_VERSION_CHECK = '1'
        PYTHONDONTWRITEBYTECODE = '1'
    }

    stages {
        stage('Preflight & Secret Hygiene') {
            steps {
                sh '''#!/usr/bin/env bash
                set -euo pipefail
                bash -n bootstrap-ec2.sh

                # Fail build if plaintext secrets or .env files were accidentally committed
                if git ls-files | grep -E '(\\.env$|client_secret.*\\.json$|\\.pem$|\\.key$)' >/dev/null; then
                    echo "ERROR: Sensitive file tracked in git!"
                    exit 1
                fi
                if git grep -nE 'AIza[0-9A-Za-z_-]{30,}|AQ\\.[0-9A-Za-z_-]{20,}' -- ':!Jenkinsfile' >/dev/null 2>&1; then
                    echo "ERROR: Potential plaintext Google/Gemini API key detected in repository!"
                    exit 1
                fi
                '''
            }
        }

        stage('Test & Validate') {
            parallel {
                stage('Cloud Backend Tests & SAM Lint') {
                    steps {
                        sh '''#!/usr/bin/env bash
                        set -euo pipefail
                        python3.12 -m venv .venv-backend
                        . .venv-backend/bin/activate
                        pip install --upgrade pip
                        pip install boto3 cfn-lint
                        pip install -r cloud-backend/src/ws_handler/requirements.txt
                        pip install -r cloud-backend/src/gmail_triage/requirements.txt
                        pip install -r cloud-backend/src/calendar_sync/requirements.txt
                        pip install -r cloud-backend/src/auth_handler/requirements.txt

                        python -m unittest discover -s cloud-backend/tests -v

                        cd cloud-backend
                        sam validate --region "${AWS_REGION}"
                        if command -v cfn-lint >/dev/null 2>&1; then
                            cfn-lint template.yaml
                        fi
                        '''
                    }
                }

                stage('Desktop Client Tests') {
                    steps {
                        sh '''#!/usr/bin/env bash
                        set -euo pipefail
                        python3.12 -m venv .venv-client
                        . .venv-client/bin/activate
                        pip install --upgrade pip
                        # Install cross-platform test dependencies (Linux CI safe)
                        pip install \
                            google-genai>=1.0.0 \
                            numpy>=1.26.0 \
                            mss>=9.0.1 \
                            Pillow>=10.3.0 \
                            google-auth>=2.29.0 \
                            google-auth-oauthlib>=1.2.0 \
                            google-api-python-client>=2.125.0 \
                            websockets>=12.0 \
                            keyring>=25.0.0 \
                            APScheduler>=3.10.4 \
                            boto3>=1.34.0 \
                            pystray>=0.19.5 \
                            sounddevice>=0.4.6 \
                            openwakeword>=0.6.0 \
                            onnxruntime>=1.17.0

                        python -m unittest discover -s desktop-client/tests -v
                        '''
                    }
                }
            }
        }

        stage('Build Distributables') {
            parallel {
                stage('Build Windows Laptop EXE') {
                    when {
                        expression { return params.BUILD_WINDOWS_EXE }
                    }
                    agent { label 'windows' }
                    steps {
                        powershell '''
                        $ErrorActionPreference = "Stop"
                        cd desktop-client
                        python -m pip install --upgrade pip
                        python -m pip install -r requirements.txt
                        python -m unittest discover -s tests -v
                        .\\build_windows_installer.ps1
                        '''
                        archiveArtifacts artifacts: 'desktop-client/dist/HeyChatbot.exe', fingerprint: true
                    }
                }

                stage('Build Android APK') {
                    when {
                        expression { return params.BUILD_ANDROID_APK }
                    }
                    steps {
                        sh '''#!/usr/bin/env bash
                        set -euo pipefail
                        cd mobile-android
                        if [[ -x ./gradlew ]]; then
                            GRADLE_CMD="./gradlew"
                        elif command -v gradle >/dev/null 2>&1; then
                            GRADLE_CMD="gradle"
                        else
                            echo "ERROR: Neither ./gradlew nor gradle is installed on this agent."
                            exit 1
                        fi

                        ${GRADLE_CMD} --no-daemon assembleDebug
                        '''
                        archiveArtifacts artifacts: 'mobile-android/app/build/outputs/apk/**/*.apk', fingerprint: true
                    }
                }
            }
        }

        stage('Deploy Cloud Backend (AWS SAM)') {
            when {
                expression { return params.DEPLOY_AWS || env.BRANCH_NAME == 'main' }
            }
            steps {
                script {
                    // Uses Jenkins AWS credentials 'aws-heychatbot-deploy' if configured,
                    // otherwise falls back to EC2 instance IAM role / OIDC.
                    def deployCmd = '''#!/usr/bin/env bash
                    set -euo pipefail
                    cd cloud-backend
                    sam build --cached --parallel
                    sam deploy \
                      --stack-name "hey-chatbot-${ENVIRONMENT}" \
                      --region "${AWS_REGION}" \
                      --capabilities CAPABILITY_IAM \
                      --no-confirm-changeset \
                      --no-fail-on-empty-changeset \
                      --resolve-s3 \
                      --parameter-overrides "Environment=${ENVIRONMENT}"

                    aws cloudformation describe-stacks \
                      --stack-name "hey-chatbot-${ENVIRONMENT}" \
                      --region "${AWS_REGION}" \
                      --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" \
                      --output table
                    '''

                    try {
                        withCredentials([
                            [
                                $class: 'AmazonWebServicesCredentialsBinding',
                                credentialsId: 'aws-heychatbot-deploy',
                                accessKeyVariable: 'AWS_ACCESS_KEY_ID',
                                secretKeyVariable: 'AWS_SECRET_ACCESS_KEY'
                            ]
                        ]) {
                            sh deployCmd
                        }
                    } catch (Exception ignored) {
                        echo "Jenkins credential 'aws-heychatbot-deploy' not set; using agent IAM role."
                        sh deployCmd
                    }
                }
            }
        }
    }

    post {
        always {
            sh '''#!/usr/bin/env bash
            rm -rf .venv-backend .venv-client cloud-backend/.aws-sam
            '''
        }
        success {
            echo "Hey Chatbot pipeline completed successfully."
        }
        failure {
            echo "Hey Chatbot pipeline failed. Review stage logs."
        }
    }
}
