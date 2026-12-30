import Foundation
import NaturalLanguage
let e = NLEmbedding.sentenceEmbedding(for:.simplifiedChinese)!
print(e.revision,e.dimension)
while let line=readLine(){
 let p=line.components(separatedBy:"|")
 for b in p.dropFirst(){print(1-e.distance(between:b,and:p[0],distanceType:.cosine))}
}
