"""Build a disposable Boot Web project from the published 4.3.2 ZIP."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
from zipfile import ZipFile

MAVEN = 'http://maven.apache.org/POM/4.0.0'
ET.register_namespace('', MAVEN)
NS = {'': MAVEN}
SHA256 = '30e00a4157946ed61a521deb635cedbb64eda56d5bc361c75998f9c2b936186b'


def element(parent, name, value=None):
    node = ET.SubElement(parent, f'{{{MAVEN}}}{name}')
    node.text = value
    return node


def dependency(deps, group, artifact, version=None):
    dep = element(deps, 'dependency')
    element(dep, 'groupId', group)
    element(dep, 'artifactId', artifact)
    if version:
        element(dep, 'version', version)
    return dep


def prepare_java17(archive, target):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise SystemExit('Expected the v4.3.2 egovframe-boot-web.zip release asset')
    target.mkdir()
    with ZipFile(archive) as source:
        source.extractall(target)
    pom = target / 'pom.xml'
    tree = ET.parse(pom)
    project = tree.getroot()
    for key, value in {'groupId': 'org.example', 'artifactId': 'boot-web', 'version': '1.0.0',
                       'name': 'boot-web', 'url': 'https://example.org', 'properties/java.version': '17'}.items():
        project.find(key, NS).text = value
    properties = project.find('properties', NS)
    element(properties, 'maven.compiler.release', '17')
    element(properties, 'lombok.version', '1.18.42')
    tree.write(pom, encoding='utf-8', xml_declaration=True)
    # Compile before replacing the Boot 2 parent or any javax imports.
    subprocess.run(['mvn', '-B', '-ntp', 'clean', 'compile'], cwd=target, check=True)
    main = target / 'target/classes/egovframework/example/EgovBootApplication.class'
    if int.from_bytes(main.read_bytes()[6:8], 'big') != 61:
        raise SystemExit('Expected Java 17 bytecode before Spring migration')
    return tree


def migrate_web(target, tree, boot):
    project = tree.getroot()
    parent = project.find('parent', NS)
    parent.find('groupId', NS).text = 'org.springframework.boot'
    parent.find('artifactId', NS).text = 'spring-boot-starter-parent'
    parent.find('version', NS).text = boot
    element(parent, 'relativePath')
    properties = project.find('properties', NS)
    properties.remove(properties.find('lombok.version', NS))
    element(properties, 'egovframe.version', '5.1.0')
    repo = project.find("repositories/repository[id='mvn2s']", NS)
    repo.find('id', NS).text = 'central'
    repo.find('url', NS).text = 'https://repo.maven.apache.org/maven2/'
    repo.find('snapshots/enabled', NS).text = 'false'
    deps = project.find('dependencies', NS)
    for dep in deps.findall("dependency[groupId='org.egovframe.rte']", NS):
        artifact = dep.find('artifactId', NS)
        artifact.text = artifact.text.removeprefix('org.').replace('.', '-')
        element(dep, 'version', '${egovframe.version}')
        exclusions = dep.find('exclusions', NS)
        if exclusions is not None:
            for item in list(exclusions):
                if item.find('artifactId', NS).text != 'spring-webflux':
                    exclusions.remove(item)
            if not len(exclusions):
                dep.remove(exclusions)
    web = deps.find("dependency[artifactId='spring-boot-starter-web']", NS)
    web.find('artifactId', NS).text = 'spring-boot-starter-webmvc'
    # All starters must use the original Log4j2 backend.
    managed = element(element(project, 'dependencyManagement'), 'dependencies')
    starter = dependency(managed, 'org.springframework.boot', 'spring-boot-starter', boot)
    exclusion = web.find('exclusions', NS)
    web.remove(exclusion)
    starter.append(exclusion)
    dependency(deps, 'org.springframework.boot', 'spring-boot-starter-aspectj')
    dependency(deps, 'org.apache.commons', 'commons-lang3')
    dependency(deps, 'org.mybatis', 'mybatis-spring', '4.1.0')
    ET.indent(tree, space='    ')
    tree.write(target / 'pom.xml', encoding='utf-8', xml_declaration=True)
    for source in (target / 'src/main/java').rglob('*.java'):
        text = source.read_text(encoding='utf-8')
        updated = (text.replace('javax.servlet.', 'jakarta.servlet.')
                   .replace('javax.validation.', 'jakarta.validation.')
                   .replace('org.thymeleaf.spring5.', 'org.thymeleaf.spring6.')
                   .replace('dataaccess.mapper.Mapper;', 'dataaccess.mapper.EgovMapper;')
                   .replace('annotationClass=Mapper.class', 'annotationClass=EgovMapper.class')
                   .replace('@Mapper\n', '@EgovMapper\n'))
        if updated != text:
            source.write_text(updated, encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('target', type=Path, help='new output directory')
    parser.add_argument('boot', choices=['4.1.4', '4.2.1'])
    args = parser.parse_args()
    migrate_web(args.target, prepare_java17(args.archive, args.target), args.boot)
