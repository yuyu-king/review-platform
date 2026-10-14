package reviewlab;

import com.github.javaparser.*;
import com.github.javaparser.ast.*;
import com.github.javaparser.ast.body.*;
import com.github.javaparser.ast.expr.MethodCallExpr;
import com.github.javaparser.symbolsolver.JavaSymbolSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.*;
import com.google.gson.Gson;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.stream.*;

/** Static source parsing only. Never loads project classes, build scripts or processors. */
public class Indexer {
    static Map<String,Object> row(Object... pairs) {
        Map<String,Object> result=new LinkedHashMap<>();
        for(int i=0;i<pairs.length;i+=2) result.put((String)pairs[i],pairs[i+1]);
        return result;
    }
    static int line(Node n) {return n.getBegin().map(p->p.line).orElse(1);}
    static String id(String path, Node n) {return path+":"+line(n)+":"+n.getBegin().map(p->p.column).orElse(1);}
    static String path(Path root,Path file) {return root.relativize(file).toString().replace('\\','/');}
    public static void main(String[] args) throws Exception {
        Path root=Paths.get(args[0]).toRealPath();
        List<Path> files;
        try(Stream<Path> stream=Files.walk(root)) {
            files=stream.filter(p->Files.isRegularFile(p)&&!Files.isSymbolicLink(p)&&p.toString().endsWith(".java"))
                .sorted().collect(Collectors.toList());
        }
        CombinedTypeSolver solver=new CombinedTypeSolver(new ReflectionTypeSolver());
        Set<Path> roots=new LinkedHashSet<>();
        for(Path file:files) {
            Path parent=file.getParent();
            while(parent!=null&&parent.startsWith(root)) {
                String relative=path(root,parent);
                if(relative.endsWith("src/main/java")||relative.endsWith("src/test/java")) {roots.add(parent);break;}
                parent=parent.getParent();
            }
        }
        if(roots.isEmpty())roots.add(root);
        for(Path source:roots)solver.add(new JavaParserTypeSolver(source));
        ParserConfiguration config=new ParserConfiguration().setLanguageLevel(ParserConfiguration.LanguageLevel.BLEEDING_EDGE)
            .setSymbolResolver(new JavaSymbolSolver(solver));
        JavaParser parser=new JavaParser(config);
        List<Map<String,Object>> symbols=new ArrayList<>(),edges=new ArrayList<>(),problems=new ArrayList<>();
        for(Path file:files) {
            String name=path(root,file);
            if(Files.size(file)>2*1024*1024){problems.add(row("path",name,"status","unresolved","reason","file size limit"));continue;}
            ParseResult<CompilationUnit> parsed=parser.parse(file);
            if(!parsed.isSuccessful())problems.add(row("path",name,"status","unresolved","reason",parsed.getProblems().toString()));
            if(!parsed.getResult().isPresent())continue;
            CompilationUnit cu=parsed.getResult().get();
            for(TypeDeclaration<?> type:cu.findAll(TypeDeclaration.class)) {
                symbols.add(row("id",id(name,type),"path",name,"line",line(type),"end_line",type.getEnd().map(p->p.line).orElse(line(type)),
                    "kind","type","name",type.getNameAsString(),"signature",type.getFullyQualifiedName().orElse(type.getNameAsString()),
                    "annotations",type.getAnnotations().stream().map(Object::toString).collect(Collectors.toList()),"status","declared"));
                if(type instanceof ClassOrInterfaceDeclaration) {
                    ClassOrInterfaceDeclaration c=(ClassOrInterfaceDeclaration)type;
                    Stream.concat(c.getExtendedTypes().stream(),c.getImplementedTypes().stream()).forEach(t-> {
                        String target=t.toString(),status="candidate";
                        try{target=t.resolve().describe();status="resolved";}catch(RuntimeException ignored){}
                        edges.add(row("kind","inherits","source_id",id(name,type),"target",target,"status",status,"path",name,"line",line(t)));
                    });
                }
            }
            for(CallableDeclaration<?> method:cu.findAll(CallableDeclaration.class)) {
                String signature=method.getSignature().asString(),status="candidate";
                try {
                    if(method instanceof MethodDeclaration)signature=((MethodDeclaration)method).resolve().getQualifiedSignature();
                    else signature=((ConstructorDeclaration)method).resolve().getQualifiedSignature();
                    status="resolved";
                }catch(RuntimeException ignored){}
                symbols.add(row("id",id(name,method),"path",name,"line",line(method),"end_line",method.getEnd().map(p->p.line).orElse(line(method)),
                    "kind","callable","name",method.getNameAsString(),"signature",signature,"status",status,
                    "annotations",method.getAnnotations().stream().map(Object::toString).collect(Collectors.toList())));
            }
            for(FieldDeclaration field:cu.findAll(FieldDeclaration.class)) {
                for(VariableDeclarator variable:field.getVariables())symbols.add(row("id",id(name,variable)+":"+variable.getNameAsString(),
                    "path",name,"line",line(field),"end_line",field.getEnd().map(p->p.line).orElse(line(field)),"kind","field",
                    "name",variable.getNameAsString(),"signature",variable.getTypeAsString()+" "+variable.getNameAsString(),"status","declared",
                    "annotations",field.getAnnotations().stream().map(Object::toString).collect(Collectors.toList())));
            }
            for(MethodCallExpr call:cu.findAll(MethodCallExpr.class)) {
                String target=call.getNameAsString(),status="unresolved";
                try{target=call.resolve().getQualifiedSignature();status="resolved";}catch(RuntimeException ignored){}
                Optional<CallableDeclaration> owner=call.findAncestor(CallableDeclaration.class);
                edges.add(row("kind","calls","source_id",owner.isPresent()?id(name,owner.get()):id(name,call),
                    "target",target,"status",status,"path",name,"line",line(call)));
            }
        }
        Map<String,String> ids=new HashMap<>();
        for(Map<String,Object> symbol:symbols)if("resolved".equals(symbol.get("status"))||"type".equals(symbol.get("kind")))ids.put((String)symbol.get("signature"),(String)symbol.get("id"));
        for(Map<String,Object> edge:edges)edge.put("target_id",ids.get(edge.get("target")));
        Map<String,Object> result=row("version","javaparser-3.26.3-v1","symbols",symbols,"edges",edges,"problems",problems,
            "limitations",Arrays.asList("Static declarations and calls only; runtime dispatch, reflection and framework wiring are not complete.","External dependencies are not downloaded; unresolved symbols remain explicit."));
        Files.write(Paths.get(args[1]),new Gson().toJson(result).getBytes(StandardCharsets.UTF_8));
    }
}
