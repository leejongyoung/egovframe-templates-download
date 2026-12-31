import dev.langchain4j.model.embedding.onnx.OnnxEmbeddingModel;
import dev.langchain4j.model.embedding.onnx.PoolingMode;
import java.util.Arrays;

class CheckEmbedding {
    public static void main(String[] args) {
        var model = new OnnxEmbeddingModel(args[0], args[1], PoolingMode.MEAN);
        float[] notice = model.embed("게시판 공지사항을 검색합니다").content().vector();
        float[] survey = model.embed("설문조사 참여 기간을 변경합니다").content().vector();
        for (float[] vector : new float[][] {notice, survey}) {
            if (vector.length != 768) throw new AssertionError("Unexpected vector dimension");
            double squaredNorm = 0;
            for (float component : vector) squaredNorm += (double) component * component;
            if (!Double.isFinite(squaredNorm) || squaredNorm == 0) throw new AssertionError("Invalid embedding");
        }
        if (Arrays.equals(notice, survey)) throw new AssertionError("Identical embeddings for different texts");
        System.out.println("Embedding: two distinct finite nonzero Korean vectors, 768 dimensions each");
    }
}
