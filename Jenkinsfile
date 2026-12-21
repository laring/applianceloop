pipeline {
    agent {
        dockerfile {
            filename 'ci/Dockerfile'
        }
    }
    options {
        timestamps()
        timeout(time: 60, unit: 'MINUTES')
    }
    stages {
        stage('Hardware required stages') {
            steps {
                sh 'sh ci/hardware.sh'
            }
        }
    }
}
